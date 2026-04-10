class InventoryUploadsController < ApplicationController
  # POST /inventory_uploads.json
  def create
    batch_id = SecureRandom.uuid
    units_params = params.require(:inventory_uploads)

    units = units_params.map do |attrs|
      InventoryUnit.new(attrs.permit(
        :name, :upc, :internal_id, :price, :quantity,
        :department, :vendor, :description, tags: [], properties: {}
      ).merge(batch_id: batch_id))
    end

    if units.all?(&:valid?) && units.all?(&:save)
      render json: { batch_id: batch_id, created: units.size }, status: :created
    else
      errors = units.reject(&:valid?).flat_map { |u| u.errors.full_messages }
      render json: { errors: errors }, status: :unprocessable_entity
    end
  end

  # GET /inventory_uploads.json
  def index
    pipeline = [
      {
        "$group" => {
          "_id"           => "$batch_id",
          "number_of_units" => { "$sum" => 1 },
          "average_price"   => { "$avg" => "$price" },
          "total_quantity"  => { "$sum" => "$quantity" }
        }
      },
      { "$sort" => { "_id" => 1 } }
    ]

    results = InventoryUnit.collection.aggregate(pipeline).map do |doc|
      {
        batch_id:        doc["_id"],
        number_of_units: doc["number_of_units"],
        average_price:   doc["average_price"]&.round(2),
        total_quantity:  doc["total_quantity"]
      }
    end

    render json: results
  end
end
