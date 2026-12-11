SLOTS = [
    {"id": slot_id, "clinician": clinician, "starts_at": starts_at, "label": label}
    for slot_id, clinician, starts_at, label in [
        ("S1", "Nurse", "2027-01-05T09:00", "Tue 5 Jan 2027, 09:00"),
        ("S2", "Nurse", "2027-01-05T14:30", "Tue 5 Jan 2027, 14:30"),
        ("S3", "GP", "2027-01-05T10:00", "Tue 5 Jan 2027, 10:00"),
        ("S4", "GP", "2027-01-06T11:00", "Wed 6 Jan 2027, 11:00"),
        ("S5", "GP", "2027-01-07T09:30", "Thu 7 Jan 2027, 09:30"),
        ("S6", "GP", "2027-01-07T15:00", "Thu 7 Jan 2027, 15:00"),
        ("S7", "Nurse", "2027-01-08T08:30", "Fri 8 Jan 2027, 08:30"),
    ]
]
