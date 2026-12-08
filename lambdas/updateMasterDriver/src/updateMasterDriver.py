import json
import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table('MasterDrivers')


def build_display_name(first, last):
    """Single source of truth for a driver's display name: 'First Last'."""
    return f"{(first or '').strip()} {(last or '').strip()}".strip()

def bad_request(message, status_code=400):
    return {
        'statusCode': status_code,
        'headers': {
            'Content-Type': 'application/json',
            'Access-Control-Allow-Origin': '*'
        },
        'body': json.dumps({'error': message})
    }


def lambda_handler(event, context):
    try:
        # Parse the request body (bad input is a 400, not a 500)
        raw = event.get('body')
        if isinstance(raw, str):
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                return bad_request('Request body must be valid JSON.')
        else:
            body = raw or {}
        if not isinstance(body, dict):
            return bad_request('Request body must be a JSON object.')

        driver_id = body.get('driverId')
        if not isinstance(driver_id, str) or not driver_id.strip():
            return bad_request('driverId is required')

        # Reject blank names instead of saving a nameless driver
        if not build_display_name(body.get('firstName'), body.get('lastName')):
            return bad_request('firstName and lastName are required')

        # Same required fields as addMasterDriver
        missing = [f for f in ['phoneNumber', 'make', 'model', 'seatCapacity'] if not str(body.get(f) or '').strip()]
        if missing:
            return bad_request(f"Missing required field(s): {', '.join(missing)}")
        try:
            seat_capacity = int(body['seatCapacity'])
        except (TypeError, ValueError):
            return bad_request('seatCapacity must be a whole number')
        if seat_capacity < 1:
            return bad_request('seatCapacity must be at least 1')

        # Core fields always present
        set_parts = [
            'firstName = :firstName',
            'lastName = :lastName',
            '#name = :name',
            'phoneNumber = :phoneNumber',
            'make = :make',
            'model = :model',
            'seatCapacity = :capacity'
        ]

        expression_values = {
            ':firstName':   body['firstName'].strip(),
            ':lastName':    body['lastName'].strip(),
            # Recomputed on every edit so it can never go stale
            ':name':        build_display_name(body['firstName'], body['lastName']),
            ':phoneNumber': body['phoneNumber'],
            ':make':        body['make'],
            ':model':       body['model'],
            ':capacity':    seat_capacity
        }

        # Copilot fields: SET if non-empty, REMOVE if empty
        remove_parts = []
        copilot_fields = ['copilotFirstName', 'copilotLastName', 'copilotPhone']

        for field in copilot_fields:
            if field in body:
                if body[field]:  # non-empty value — set it
                    set_parts.append(f'{field} = :{field}')
                    expression_values[f':{field}'] = body[field]
                else:  # empty string — remove the attribute entirely
                    remove_parts.append(field)

        # Build final update expression
        update_expression = 'SET ' + ', '.join(set_parts)
        if remove_parts:
            update_expression += ' REMOVE ' + ', '.join(remove_parts)

        # Only update a driver that exists (ADMIN-015): a wrong driverId used to create
        # a new, half-empty driver record instead of failing.
        try:
            response = table.update_item(
                Key={'driverId': driver_id},
                UpdateExpression=update_expression,
                ConditionExpression='attribute_exists(driverId)',
                ExpressionAttributeNames={'#name': 'name'},  # 'name' is a DynamoDB reserved word
                ExpressionAttributeValues=expression_values,
                ReturnValues='ALL_NEW'
            )
        except ClientError as e:
            if e.response['Error']['Code'] == 'ConditionalCheckFailedException':
                return bad_request('Driver not found. They may have been deleted; reload the page.', 404)
            raise

        return {
            'statusCode': 200,
            'headers': {
                'Content-Type': 'application/json',
                'Access-Control-Allow-Origin': '*',
                'Access-Control-Allow-Headers': 'Content-Type',
                'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS'
            },
            'body': json.dumps({
                'message': 'Driver updated successfully',
                'driver': response['Attributes']
            }, default=str)
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'headers': {
                'Content-Type': 'application/json',
                'Access-Control-Allow-Origin': '*'
            },
            'body': json.dumps({'error': str(e)})
        }
