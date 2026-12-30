def next_dairy_farmer_number(cursor, dairy_id):
    cursor.execute("""
        SELECT dairy_farmer_no
        FROM farmers
        WHERE dairy_id = %s
        ORDER BY dairy_farmer_no DESC
        LIMIT 1
        FOR UPDATE
    """, (dairy_id,))
    last_farmer = cursor.fetchone()

    if last_farmer is None:
        return 1

    last_number = (
        last_farmer["dairy_farmer_no"]
        if isinstance(last_farmer, dict)
        else last_farmer[0]
    )
    return int(last_number) + 1
