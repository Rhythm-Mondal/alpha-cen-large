INVOICE_FIELDS = {
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "subtotal",
    "tax",
    "total",
    "currency",
}

LINE_ITEM_FIELDS = {
    "order",
    "description",
    "quantity",
    "unit",
    "unit_price",
    "tax",
    "total_price",
}

CRITICAL_INVOICE_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "total",
)
