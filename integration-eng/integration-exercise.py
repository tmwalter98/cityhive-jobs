import argparse
import csv
import io
import json
import re
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List

import httpx
from bs4 import BeautifulSoup

# 1. Using requests or any other HTTP library, grab the file HTML from: https://bitbucket.org/cityhive/jobs/src/master/integration-eng/integration-entryfile.html
# 2. Then, parse the URL for the csv file located in the S3 bucket (as part of the script, not by hand)
# 3. Make a GET request to Amazon's S3 with the details from #2 and save the to `local_file_path`
HTML_FILE_URL = "https://bitbucket.org/cityhive/jobs/raw/47fb39b480e7e5b588a5f57e6e068cea9fcbfcb2/integration-eng/integration-entryfile.html"
LOCAL_FILE_PATH = "./inventory.csv"


def save_inventory_file(source_url: str, file_path: str) -> None:
  with httpx.Client() as client:
    # Get HTML file with CSV object location details
    res = client.get(source_url)
    res.raise_for_status()

    # Parse HTML File, extract CSV location vars
    soup = BeautifulSoup(res.content, "html.parser")

    bucket = soup.find(id="bucket-value").get_text(strip=True)
    region = soup.find(id="region-value")["data-region"]

    object_div = soup.find(id="object-value")
    top_path_span = object_div.find("span", class_="path")
    path_parts = [s.get_text(strip=True) for s in top_path_span.find_all("span", class_="path")]
    object_path = "/" + "/".join(path_parts)

    # Build S3 object location
    url = f"https://{bucket}.s3.{region}.amazonaws.com{object_path}"

    # Get S3 object
    res1 = client.get(url)
    res1.raise_for_status()

    with open(file_path, "w", encoding="utf-8") as f:
      f.write(res1.text)


def load_inventory_file(source_url: str) -> io.StringIO:
  with httpx.Client() as client:
    # Get HTML file with CSV object location details
    res = client.get(source_url)
    res.raise_for_status()

    # Parse HTML File, extract CSV location vars
    soup = BeautifulSoup(res.content, "html.parser")

    bucket = soup.find(id="bucket-value").get_text(strip=True)
    region = soup.find(id="region-value")["data-region"]

    object_div = soup.find(id="object-value")
    top_path_span = object_div.find("span", class_="path")
    path_parts = [s.get_text(strip=True) for s in top_path_span.find_all("span", class_="path")]
    object_path = "/" + "/".join(path_parts)

    # Build S3 object location
    url = f"https://{bucket}.s3.{region}.amazonaws.com{object_path}"

    # Get S3 object
    res1 = client.get(url)
    res1.raise_for_status()

    return io.StringIO(res1.text.strip())


def process_line(line):
  line_dict = {"tags": []}

  # Add a department column to the export, there's a column in the import that contains that information.
  line_dict["department"] = line["Dept_ID"]

  # If the UPC column contains something other than a string of digits at a length greater than 5, leave upc blank and populate "internal_id" with the record's ItemNum prefixed by "biz_id_".
  item_num = line["ItemNum"]
  line_dict.update({"sku": item_num})
  if isinstance(item_num, str) and re.fullmatch(r"\d{6,}", item_num):
    line_dict["upc"] = item_num
    line_dict["internal_id"] = None
  elif isinstance(item_num, str):
    line_dict["upc"] = None
    line_dict["internal_id"] = f"biz_id_{item_num}"
  else:
    line_dict["upc"] = None
    line_dict["internal_id"] = None

  # Increase the price by 7% if the original has more than 30% margin over the cost, otherwise increase the price by 9%. Round the final result to the 2nd decimal point.
  try:
    cost = float(line["Cost"])
    price = float(line["Price"])

    margin_over_cost = (price - cost) / cost if cost > 0 else 0
    if margin_over_cost > 0.30:
      line_dict["price"] = round(price * 1.07, 2)
      line_dict["tags"].append("high_margin")
    else:
      line_dict["price"] = round(price * 1.09, 2)
      line_dict["tags"].append("low_margin")
  except (ValueError, TypeError):
    line_dict.update({"price": None})

  # Add a name column that is a concatenation of the item and itemextra columns
  item_name = line.get("ItemName", "")
  item_extra = line.get("ItemName_Extra", "")
  line_dict["name"] = f"{item_name} {item_extra}".strip()

  # Add a properties column containing a JSON dict with department, vendor, and description
  line_dict["properties"] = json.dumps(
    {
      "department": line.get("Dept_ID"),
      "vendor": line.get("Vendor_Number"),
      "description": line.get("ExtendedDescription"),
    }
  )

  line_dict["quantity"] = line["Quantity"]

  # Adding last_sold for year filter
  line_dict["last_sold"] = None
  try:
    line_dict["last_sold"] = datetime.strptime(line["Last_Sold"], "%Y-%m-%d %H:%M:%S.%f")
  except (ValueError, TypeError):
    line_dict["last_sold"] = None

  return line_dict


def parse_file(file_text: io.StringIO) -> List[Dict[str, Any]]:
  results0 = []
  raw = csv.DictReader(f=file_text, delimiter="|")
  for row in raw:
    line = process_line(row)
    results0.append(line)

  return results0


def post_process_file(inventory: List[Dict[str, Any]], year_filter: int = 2020) -> List[Dict[str, Any]]:
  """Adds `duplicate` tag and filters for year."""

  # duplicate_sku if the input file contains the same ItemNum for multiple rows.
  # -> This is flagging duplicates before filtering sell year
  skus = Counter()
  for i in inventory:
    skus[i["sku"]] += 1
  for i in inventory:
    if skus[i["sku"]] > 1:
      i["tags"].append("duplicate_sku")

  # The output should only contain item that were sold during 2020
  # We will assume that "sold during 2020" means a sale was made for the item. The only col we have indicating sale is 'Last_Sold'
  # Alternatively, I could see this as any item with year 2020 falling within range 'ReleaseDate' and 'Last_Sold,' but we will filter for the latter.
  # -> Aware this returns `last_sold` field. I would verify this is ok to do.
  inventory1 = []
  for r in inventory:
    if isinstance(r["last_sold"], datetime) and r["last_sold"].year == year_filter:
      inventory1.append(r)
  return inventory1


# START Storage and Validation API
def generate_csv(data: List[Dict[str, Any]], out_file_path: str) -> None:
  """Writes a list of dicts to a CSV file, inferring headers from the first record.

  Args:
    data: List of records to write. All dicts should share the same keys.
    out_file_path: Destination file path for the CSV (e.g. "output/report.csv")."""

  keys = set()
  for e in data:
    keys |= e.keys()

  with open(out_file_path, mode="w", newline="", encoding="utf-8") as output_file:
    dict_writer = csv.DictWriter(output_file, fieldnames=keys)
    dict_writer.writeheader()
    dict_writer.writerows(data)


def upload(data: List[Dict[str, Any]]) -> None:
  """Uploads inventory to API.

  Args:
    data: List of inventory records to upload. Each dict represents
        a single inventory item. Non-serializable values are
        coerced to strings.

  Raises:
    httpx.HTTPStatusError: If the API returns a non-2xx response.
    httpx.TimeoutException: If the request exceeds the 20s timeout."""

  res = httpx.post(
    "http://localhost:3000/inventory_uploads.json",
    headers={"Content-Type": "application/json"},
    content=json.dumps({"inventory_uploads": data}, default=str),
    timeout=20,  # The Ruby API inserts are not the most efficient
  )
  res.raise_for_status()


def list_uploads() -> List[Dict[str, Any]]:
  """Fetches all inventory uploads from the API.

  Returns:
    List of inventory upload records as dicts.

  Raises:
    httpx.HTTPStatusError: If the API returns a non-2xx response."""

  res = httpx.get("http://localhost:3000/inventory_uploads.json")
  res.raise_for_status()
  return res.json()


# END Storage and Validation API

if __name__ == "__main__":
  parser = argparse.ArgumentParser(description="Inventory data tool")
  parser.add_argument(
    "command",
    choices=["generate_csv", "upload", "list_uploads"],
    help="Action to perform",
  )
  args = parser.parse_args()

  if args.command == "generate_csv":
    file_text = load_inventory_file(source_url=HTML_FILE_URL)

    inventory = parse_file(file_text=file_text)
    inventory_processed = post_process_file(inventory=inventory)

    generate_csv(inventory_processed, LOCAL_FILE_PATH)
  elif args.command == "upload":
    with open(LOCAL_FILE_PATH, mode="r", encoding="utf-8") as fp:
      data = list(csv.DictReader(f=fp))
    upload(data=data)
  elif args.command == "list_uploads":
    list_uploads_data = list_uploads()
    print(json.dumps(list_uploads_data, indent=4))

  print("Finished!")