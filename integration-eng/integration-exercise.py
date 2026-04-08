import csv


# 1. Using requests or any other HTTP library, grab the file HTML from: https://bitbucket.org/cityhive/jobs/src/master/integration-eng/integration-entryfile.html 
# 2. Then, parse the URL for the csv file located in the S3 bucket (as part of the script, not by hand)
# 3. Make a GET request to Amazon's S3 with the details from #2 and save the to `local_file_path`
initial_html_file="url-to-html-file"
local_file_path = "path-to-exported-file"


def process_line(line):
  if len(line) > 10:
    return {
      'upc': line[0],
      'price': line[4],
      'quantity': line[5]
    }

with open(local_file_path, 'r') as in_file:
  reader = csv.reader(in_file, delimiter='|')
  for line in reader:
    l = process_line(line)
    if l: print(l)

print("Finished!")