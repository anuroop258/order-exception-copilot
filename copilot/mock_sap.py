"""Read-only synthetic SAP-style HTTP service; not an SAP implementation."""
from fastapi import FastAPI, HTTPException
from .scenarios import scenarios

app = FastAPI(title='Mock SAP-style Order and Inventory API')
ROWS = {s.order_id:s for s in scenarios()}

@app.get('/orders/{order_id}')
def order(order_id: str):
    s = ROWS.get(order_id)
    if not s: raise HTTPException(404, 'Order not found')
    if s.order_status != 200: raise HTTPException(s.order_status, 'Order source error')
    return {'order_id': order_id, 'sku': f'SKU-{order_id}', 'requested_qty': s.quantity}

@app.get('/inventory/{sku}')
def inventory(sku: str):
    s = ROWS.get(sku.removeprefix('SKU-'))
    if not s: raise HTTPException(404, 'Inventory not found')
    if s.inventory_status != 200: raise HTTPException(s.inventory_status, 'Inventory source error')
    return {'sku': sku, 'available_qty': s.available}
