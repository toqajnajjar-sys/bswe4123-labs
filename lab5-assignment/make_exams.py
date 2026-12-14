import csv

rooms = ["R101", "R102", "R201", "LAB1", "HALL"]
dates = ["2026-01-10", "2026-01-11"]
times = ["09:00", "11:00", "13:00", "15:00"]
courses = ["BSWE4321", "BSWE4123", "BSWE3311", "BSWE3420", "BSWE2210"]

rows = []
n = 0

for room in rooms:
    for date in dates:
        for t in times:
            n += 1
            if n > 36:
                break
            rows.append(
                [
                    f"E{n:04d}",
                    courses[(n - 1) % len(courses)],
                    room,
                    date,
                    t,
                    90,
                ]
            )

with open("exams.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(
        ["exam_id", "course_code", "room_id", "date", "start_time", "duration_min"]
    )
    writer.writerows(rows)

print(f"wrote {len(rows)} exams to exams.csv")