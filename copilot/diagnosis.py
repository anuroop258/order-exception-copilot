"""Evidence-driven classifier: never guesses inventory from missing data."""
from datetime import datetime, timezone
from urllib.parse import quote
import httpx
from pydantic import BaseModel, Field, ValidationError, ConfigDict

class Order(BaseModel):
    model_config = ConfigDict(strict=True)
    order_id: str = Field(min_length=1, max_length=80)
    sku: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_-]+$')
    requested_qty: int = Field(gt=0)

class Inventory(BaseModel):
    model_config = ConfigDict(strict=True)
    sku: str
    available_qty: int = Field(ge=0)

class SapClient:
    def __init__(self, client, attempts=2):
        self.client, self.attempts = client, attempts
    def read(self, path, model, identity, value):
        for attempt in range(1, self.attempts+1):
            try:
                response = self.client.get(path)
            except httpx.RequestError:
                if attempt == self.attempts:
                    return None, {'source':path, 'status':'NETWORK_ERROR','attempts':attempt}
                continue
            status = response.status_code
            if status in (408,429) or status>=500:
                if attempt == self.attempts:
                    return None, {'source':path, 'status':status,'attempts':attempt}
                continue
            if status != 200:
                return None, {'source':path, 'status':status,'attempts':attempt}
            try:
                record = model.model_validate(response.json())
                if getattr(record, identity) != value: raise ValueError('identity mismatch')
            except (ValidationError, ValueError, TypeError):
                return None, {'source':path, 'status':'INVALID_RESPONSE','attempts':attempt}
            return record, {'source':path,'status':200,'attempts':attempt,'record':record.model_dump()}
        raise RuntimeError('attempts must be positive')


def investigate(order_id, sap):
    order, evidence = sap.read('/orders/'+quote(order_id,safe=''), Order, 'order_id', order_id)
    observations = [evidence]
    def unavailable(e, name):
        if e['status']==404:
            return 'MISSING_RECORD', f'{name} record is missing (HTTP 404); delay cause cannot be confirmed.', 'Verify master data and record synchronization.'
        return 'API_UNAVAILABLE', f'{name} source could not provide a valid record ({e["status"]}); delay cause cannot be confirmed.', 'Restore source access and rerun investigation.'
    if order is None:
        cause, explanation, next_step = unavailable(evidence,'Order')
    else:
        inv, evidence = sap.read('/inventory/'+quote(order.sku,safe=''), Inventory, 'sku', order.sku)
        observations.append(evidence)
        if inv is None:
            cause, explanation, next_step = unavailable(evidence,'Inventory')
        elif inv.available_qty < order.requested_qty:
            deficit = order.requested_qty - inv.available_qty
            cause = 'STOCK_SHORTAGE'
            explanation = (f'Order requires {order.requested_qty} units of {order.sku}; '
                           f'{inv.available_qty} available. Shortfall: {deficit} units. Likely stock-related delay.')
            next_step = 'Review replenishment and confirm revised delivery promise.'
        else:
            cause = 'NO_EXCEPTION'
            explanation = f'{inv.available_qty} units available for {order.requested_qty} requested; no stock shortage evidenced.'
            next_step = 'Investigate other delay causes if needed.'
    draft = None if cause=='NO_EXCEPTION' else {
        'title': f'{cause}: {order_id}', 'description': explanation,
        'recommended_action': next_step, 'order_id': order_id}
    return {'order_id':order_id,'cause':cause,'explanation':explanation,'evidence':observations,
            'draft':draft,'observed_at':datetime.now(timezone.utc).isoformat()}
