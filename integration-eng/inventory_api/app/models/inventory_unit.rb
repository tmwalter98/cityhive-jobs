class InventoryUnit
  include Mongoid::Document
  include Mongoid::Timestamps

  field :batch_id,    type: String
  field :name,        type: String
  field :upc,         type: String
  field :internal_id, type: String
  field :price,       type: Float
  field :quantity,    type: Float
  field :department,  type: String
  field :vendor,      type: String
  field :description, type: String
  field :properties,  type: Hash
  field :tags,        type: Array, default: []

  validates :batch_id, presence: true
  validates :price,    numericality: { greater_than_or_equal_to: 0 }, allow_nil: true
  validates :quantity, numericality: { greater_than_or_equal_to: 0 }, allow_nil: true
end
