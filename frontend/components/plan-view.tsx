"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { canEditPlan, isOwnTask, roleLabel } from "@/lib/plan/access";
import { loadPlan, type LoadResult, type PlanSource } from "@/lib/plan/load";
import { createSupabasePlanSource } from "@/lib/plan/supabase-source";
import type { Member, Plan, Task } from "@/lib/plan/types";

type Props = {
  projectId: string;
  // Injected in tests; the app uses the Supabase source.
  source?: PlanSource;
};

export function PlanView({ projectId, source }: Props) {
  const router = useRouter();
  const [attempt, setAttempt] = useState(0);
  // Results are keyed by project and retry count, so a stale result is never shown.
  const [loaded, setLoaded] = useState<{ key: string; result: LoadResult } | null>(null);
  const key = `${projectId}:${attempt}`;

  useEffect(() => {
    let cancelled = false;
    const planSource = source ?? createSupabasePlanSource();
    loadPlan(planSource, projectId).then((next) => {
      if (cancelled) return;
      setLoaded({ key, result: next });
      if (next.status === "unauthenticated") router.replace("/login");
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, attempt, router, source, key]);

  const result = loaded && loaded.key === key ? loaded.result : null;

  if (result === null) return <p>Loading plan...</p>;
  if (result.status === "unauthenticated") return <p>Redirecting to log in...</p>;
  if (result.status === "not_found") return <p>Project not found.</p>;
  if (result.status === "error") {
    return (
      <section>
        <p role="alert">{result.message}</p>
        <button type="button" onClick={() => setAttempt((n) => n + 1)}>
          Retry
        </button>
      </section>
    );
  }

  return <PlanContent plan={result.plan} viewer={result.viewer} />;
}

function PlanContent({ plan, viewer }: { plan: Plan; viewer: Member }) {
  const { project, members, milestones } = plan;
  const editor = canEditPlan(viewer.role);
  const memberName = (id: string | null) =>
    id === null ? "Unassigned" : (members.find((m) => m.id === id)?.display_name ?? "Unknown");
  const hasTasks = milestones.some((m) => m.tasks.length > 0);

  return (
    <section>
      <header>
        <h1>{project.name}</h1>
        <p>Deadline: {project.deadline}</p>
        <p>
          Your role: <strong>{roleLabel(viewer.role)}</strong>
        </p>
        <p>{project.description}</p>
        {project.goals && <p>Goals: {project.goals}</p>}
      </header>

      {!hasTasks && project.plan_status === "generating" && <p>The plan is being generated...</p>}
      {!hasTasks && project.plan_status !== "generating" && (
        <p>{editor ? "No plan yet." : "Plan not generated yet."}</p>
      )}

      {milestones.map((milestone) => (
        <article key={milestone.id}>
          <h2>{milestone.title}</h2>
          <p>
            {milestone.start_date} to {milestone.end_date}
          </p>
          {milestone.description && <p>{milestone.description}</p>}
          <ul>
            {milestone.tasks.map((task) => (
              <TaskItem
                key={task.id}
                task={task}
                assignee={memberName(task.assignee_member_id)}
                isYours={isOwnTask(task, viewer)}
              />
            ))}
          </ul>
        </article>
      ))}
    </section>
  );
}

function TaskItem({ task, assignee, isYours }: { task: Task; assignee: string; isYours: boolean }) {
  return (
    <li>
      <strong>{task.title}</strong> {isYours && <span>(yours)</span>} — {assignee}, {task.start_date}
      {" to "}
      {task.end_date}, {task.status === "done" ? "Done" : "To do"}
    </li>
  );
}
