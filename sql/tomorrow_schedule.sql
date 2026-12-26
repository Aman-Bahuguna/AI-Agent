-- Demo Query: Tomorrow's Final Schedule Grouped by Technician
SELECT
    t.technician_id,
    t.name AS technician_name,
    t.zone,
    fs.visit_date,
    fs.time_slot,
    fs.visit_id,
    c.name AS customer_name,
    c.phone,
    v.appliance,
    COALESCE(v.issue_summary, 'Pending details') AS issue_summary,
    COALESCE(c.landmark, 'N/A') AS landmark,
    fs.source,
    fs.decision_reason
FROM final_schedule fs
JOIN technicians t ON t.technician_id = fs.technician_id
JOIN visits v ON v.visit_id = fs.visit_id
JOIN customers c ON c.customer_id = fs.customer_id
WHERE fs.visit_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY t.name, fs.time_slot;
