import { ViewTransition, type ReactNode } from "react";
import { Link } from "react-router";
import type { CourseCard as Course } from "../api/types";
import { useTilt } from "../motion";
import { Stars, pct } from "./ui";

/** View-transition name shared by a course's card title and its detail-page heading. */
export const courseTitleVT = (slug: string) => `course-title-${slug.replace(/[^A-Za-z0-9_-]/g, "_")}`;

export function CourseCard({ course, children, footer }: { course: Course; children?: ReactNode; footer?: ReactNode }) {
  const tilt = useTilt<HTMLElement>();
  return (
    <article ref={tilt} className="card course-card">
      <div className="course-meta">
        {course.domain && <span>{course.domain}</span>}
        {course.category && <span>· {course.category}</span>}
      </div>
      <h3>
        <ViewTransition name={courseTitleVT(course.slug)} share="morph" default="none">
          <Link to={`/courses/${encodeURIComponent(course.slug)}`}>{course.title}</Link>
        </ViewTransition>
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
