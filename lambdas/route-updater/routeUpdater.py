import json
import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError

VALID_ROUTES = ('Route1', 'Route2', 'Route3')


def lambda_handler(event, context):
    dynamodb = boto3.resource('dynamodb')
    table = dynamodb.Table('Destinations')
    
    try:
        # Handle CORS preflight
        if event.get('httpMethod') == 'OPTIONS':
            return {
                'statusCode': 200,
                'headers': {
                    'Access-Control-Allow-Origin': '*',
                    'Access-Control-Allow-Headers': 'Content-Type',
                    'Access-Control-Allow-Methods': 'GET, POST, PUT, OPTIONS'
                },
                'body': ''
            }
        
        # Parse request body
        if not event.get('body'):
            raise ValueError("Missing request body")
            
        body = json.loads(event['body'])
        
        # Validate required fields
        required_fields = ['eventId', 'updates']
        for field in required_fields:
            if field not in body:
                raise ValueError(f"Missing required field: {field}")
        
        event_id = body['eventId']
        updates = body['updates']  # List of {zone, label, newRoute}
        
        print(f"DEBUG - Processing {len(updates)} route updates for event: {event_id}")
        
        # Process each update
        success_count = 0
        error_count = 0
        errors = []
        
        if not isinstance(updates, list):
            raise ValueError("updates must be a list")

        for update in updates:
            try:
                zone = update.get('zone') if isinstance(update, dict) else None
                label = update.get('label') if isinstance(update, dict) else None
                new_route = update.get('newRoute') if isinstance(update, dict) else None

                if not zone or not label or not new_route:
                    errors.append(f"Skipped an update with a missing zone, label or route: {update}")
                    error_count += 1
                    continue
                if new_route not in VALID_ROUTES:
                    errors.append(f"Skipped {label}: '{new_route}' is not one of {', '.join(VALID_ROUTES)}")
                    error_count += 1
                    continue
                
                print(f"DEBUG - Updating {label} to {new_route}")
                
                # Update using the key structure: EventID + Label.
                # Only update a location that exists in this event and zone (ADMIN-015):
                # a wrong label used to create a new, empty location record instead of failing.
                response = table.update_item(
                    Key={
                        'EventID': event_id,
                        'Label': label
                    },
                    UpdateExpression='SET ActiveRoute = :route',
                    ConditionExpression='attribute_exists(EventID) AND #zone = :zone',
                    ExpressionAttributeNames={'#zone': 'Zone'},
                    ExpressionAttributeValues={
                        ':route': new_route,
                        ':zone': zone
                    },
                    ReturnValues='UPDATED_NEW'
                )
                
                success_count += 1
                print(f"DEBUG - Successfully updated {label} to {new_route}")
                
            except ClientError as e:
                if e.response['Error']['Code'] == 'ConditionalCheckFailedException':
                    error_msg = f"{label}: not found in {event_id} Zone {zone}. Nothing was changed."
                    print(f"ERROR - {error_msg}")
                    errors.append(error_msg)
                    error_count += 1
                    continue
                error_msg = f"Failed to update {update.get('label', 'unknown')}: {str(e)}"
                print(f"ERROR - {error_msg}")
                errors.append(error_msg)
                error_count += 1
            except Exception as e:
                error_msg = f"Unexpected error updating {update.get('label', 'unknown')}: {str(e)}"
                print(f"ERROR - {error_msg}")
                errors.append(error_msg)
                error_count += 1
        
        # Return results
        return {
            'statusCode': 200,
            'headers': {
                'Access-Control-Allow-Origin': '*',
                'Access-Control-Allow-Headers': 'Content-Type',
                'Content-Type': 'application/json'
            },
            'body': json.dumps({
                'success': error_count == 0,
                'message': f'Updated {success_count} routes successfully',
                'error': '; '.join(errors) if errors else None,
                'successCount': success_count,
                'errorCount': error_count,
                'errors': errors,
                'eventId': event_id
            })
        }
        
    except ValueError as e:
        print(f"ERROR - Validation error: {str(e)}")
        return {
            'statusCode': 400,
            'headers': {
                'Access-Control-Allow-Origin': '*',
                'Content-Type': 'application/json'
            },
            'body': json.dumps({
                'success': False,
                'error': f'Validation error: {str(e)}'
            })
        }
    except Exception as e:
        print(f"ERROR - Unexpected error: {str(e)}")
        return {
            'statusCode': 500,
            'headers': {
                'Access-Control-Allow-Origin': '*',
                'Content-Type': 'application/json'
            },
            'body': json.dumps({
                'success': False,
                'error': f'Server error: {str(e)}'
            })
        }