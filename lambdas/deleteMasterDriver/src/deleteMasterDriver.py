import json
from datetime import datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table('MasterDrivers')
operations_table = dynamodb.Table('DailyOperations')

HEADERS = {
    'Content-Type': 'application/json',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type',
    'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS'
}


def respond(status_code, payload):
    return {'statusCode': status_code, 'headers': HEADERS, 'body': json.dumps(payload)}


def las_vegas_today():
    """Today's date in Las Vegas (YYYY-MM-DD), the same date the pages use for the board."""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo('America/Los_Angeles'))
    except Exception:
        now = datetime.now(timezone(timedelta(hours=-8)))   # fallback: Pacific Standard Time
    return now.strftime('%Y-%m-%d')


def daily_rows_for(driver_id):
    """Every DailyOperations row for this driver (one per event date), following pagination."""
    kwargs = {'KeyConditionExpression': Key('driverId').eq(driver_id)}
    rows = []
    while True:
        response = operations_table.query(**kwargs)
        rows.extend(response.get('Items', []))
        if 'LastEvaluatedKey' not in response:
            return rows
        kwargs['ExclusiveStartKey'] = response['LastEvaluatedKey']


def lambda_handler(event, context):
    try:
        # ── Read and check the request (ADMIN-014: bad input is a 400, not a 500) ──
        body = {}
        raw = event.get('body')
        if raw:
            if isinstance(raw, str):
                try:
                    body = json.loads(raw)
                except json.JSONDecodeError:
                    return respond(400, {'error': 'Request body must be valid JSON.'})
            else:
                body = raw
        if not isinstance(body, dict):
            return respond(400, {'error': 'Request body must be a JSON object.'})

        driver_id = body.get('driverId') or (event.get('pathParameters') or {}).get('driverId')
        if not isinstance(driver_id, str) or not driver_id.strip():
            return respond(400, {'error': 'driverId is required.'})
        driver_id = driver_id.strip()

        today = body.get('eventDate') or las_vegas_today()

        # ── The driver must exist ──
        driver = table.get_item(Key={'driverId': driver_id}).get('Item')
        if not driver:
            return respond(404, {'error': 'Driver not found. They may already have been deleted.'})
        name = f"{(driver.get('firstName') or '').strip()} {(driver.get('lastName') or '').strip()}".strip() \
            or driver.get('name') or 'This driver'

        # ── Never delete a driver who is on today's board ──
        rows = daily_rows_for(driver_id)
        for row in rows:
            status = row.get('status') or 'Checked Out'
            if row.get('eventDate') == today and status != 'Checked Out':
                car = row.get('carNumber')
                car_text = f" with car {car}" if car else ''
                return respond(409, {
                    'error': f"{name} is on today's board as {status}{car_text}. "
                             f"Check them out on Driver Tracking before deleting."
                })

        # ── Delete their daily rows, then the driver ──
        with operations_table.batch_writer() as batch:
            for row in rows:
                batch.delete_item(Key={'driverId': row['driverId'], 'eventDate': row['eventDate']})
        table.delete_item(Key={'driverId': driver_id})

        print(f"Deleted driver {driver_id} ({name}) and {len(rows)} daily row(s)")
        return respond(200, {
            'message': 'Driver deleted successfully',
            'driverId': driver_id,
            'deletedDailyRows': len(rows)
        })
    except Exception as e:
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return respond(500, {'error': str(e)})
