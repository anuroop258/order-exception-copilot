"""Fixed synthetic benchmark. Expected labels are never passed to the classifier."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Scenario:
    order_id: str
    order_status: int
    inventory_status: int
    quantity: int
    available: int
    expected: str
    approve: bool


def scenarios():
    rows = []
    def add(order_status, inventory_status, quantity, available, expected, approve):
        rows.append(Scenario(f'SO-{len(rows)+1:04}', order_status, inventory_status,
                             quantity, available, expected, approve))
    for i in range(10):
        add(200, 200, 15+i*3, i*2, 'STOCK_SHORTAGE', True)
    for i in range(10):
        add(404 if i<5 else 200, 200 if i<5 else 404, 10+i, 0,
            'MISSING_RECORD', True)
    for i in range(10):
        add(503 if i<5 else 200, 200 if i<5 else 503, 10+i, 0,
            'API_UNAVAILABLE', True)
    for i in range(10):
        if i<4: add(200, 200, 25+i, 1+i, 'STOCK_SHORTAGE', False)
        elif i<7: add(200, 404, 25+i, 0, 'MISSING_RECORD', False)
        else: add(200, 503, 25+i, 0, 'API_UNAVAILABLE', False)
    return rows
