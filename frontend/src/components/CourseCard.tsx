import type { ReactNode } from "react";
import { Link } from "react-router";
import type { CourseCard as Course } from "../api/types";
import { Stars, pct } from "./ui";

export function CourseCard({ course, children, footer }: { course: Course; children?: ReactNode; footer?: ReactNode }) {
  return (
    <article className="card course-card">
      <div className="course-meta">
        {course.domain && <span>{course.domain}</span>}
        {course.category && <span>· {course.category}</span>}
      </div>
      <h3>
        <Link to={`/courses/${encodeURIComponent(course.slug)}`}>{course.title}</Link>
      </h3>
      <div className="course-facts">
        <span>{course.provider}</span>
        {course.difficulty && <span className="tag">{course.difficulty}</span>}
        <Stars value={course.rating} />
        {course.n_reviews > 0 && (
          <span className="muted" title="Share of learner reviews the sentiment model classifies as positive">
            {course.n_reviews.toLocaleString()} reviews{course.share_positive !== null && ` · ${pct(course.share_positive)} positive`}
          </span>
        )}
      </div>
      {course.snippet && <p className="snippet">{course.snippet}…</p>}
      {children}
      {footer && <div className="card-footer">{footer}</div>}
    </article>
  );
}
