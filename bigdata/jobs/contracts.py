"""Raw-file contracts shared by the Spark jobs (standard library only: runs on YARN workers).

Header names and their order mirror pipeline/contracts.py (a test keeps them identical).
Bronze tables rename the source headers to snake_case so Hive and Spark SQL can use them
without quoting; nothing else about the values changes in the bronze layer.
"""
from __future__ import annotations

RAW_SOURCES: dict[str, dict] = {
    "coursera_courses_2021": {
        "member": "Coursera.csv",
        "table": "courses_2021",
        "columns": {
            "Course Name": "course_name",
            "University": "university",
            "Difficulty Level": "difficulty_level",
            "Course Rating": "course_rating",
            "Course URL": "course_url",
            "Course Description": "course_description",
            "Skills": "skills",
        },
    },
    "coursera_reviews_100k": {
        "member": "reviews_by_course.csv",
        "table": "reviews_by_course",
        "columns": {"CourseId": "course_id", "Review": "review", "Label": "label"},
    },
}

# Position of the record in its source file (0-based, header excluded). The existing
# pipeline keeps the first occurrence of duplicates, so order must survive into Spark.
ROW_COLUMN = "source_row"
