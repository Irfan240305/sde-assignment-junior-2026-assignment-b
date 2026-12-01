import json

from solution.dispatcher.results import apply_result


def reconcile_ended_calls(database, provider, retry_policy):
    connection = database.connect()
    try:
        calls = connection.execute(
            """
            SELECT request_id, call_sid, state, result_json
            FROM calls
            WHERE state IN ('accepted', 'ended')
            ORDER BY created_at, request_id
            """
        ).fetchall()
        calls = [dict(row) for row in calls]
    finally:
        connection.close()

    recovered = 0
    for call in calls:
        if call["state"] == "ended":
            result = json.loads(call["result_json"])
        else:
            provider_call = provider.get_call(call["call_sid"])
            if not provider_call or provider_call.get("state") != "ended":
                continue
            result = provider_call.get("result")
            if not result:
                continue

        if apply_result(database, result, retry_policy):
            recovered += 1

    return recovered