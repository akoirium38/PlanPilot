import { describe, expect, it, vi } from "vitest";
import { LOAD_ERROR_MESSAGE, groupTasks, loadPlan, type PlanSource } from "@/lib/plan/load";
import type { Member, Milestone, Project, Task } from "@/lib/plan/types";

const project: Project = {
  id: "p1",
  name: "Demo",
  description: "Desc",
  goals: null,
  deadline: "2027-01-31",
  plan_status: "ready",
};

const leader: Member = { id: "m1", user_id: "u1", display_name: "Lee", team_role: "BE", role: "leader" };
const dev: Member = { id: "m2", user_id: "u2", display_name: "Dev", team_role: "FE", role: "member" };

const milestones: Milestone[] = [
  { id: "ms2", title: "Second", description: null, start_date: "2027-01-10", end_date: "2027-01-20", position: 2 },
  { id: "ms1", title: "First", description: null, start_date: "2027-01-01", end_date: "2027-01-09", position: 1 },
];

const tasks: Task[] = [
  { id: "t2", milestone_id: "ms1", assignee_member_id: "m2", title: "B", description: null, start_date: "2027-01-02", end_date: "2027-01-03", status: "todo", position: 2 },
  { id: "t1", milestone_id: "ms1", assignee_member_id: null, title: "A", description: null, start_date: "2027-01-01", end_date: "2027-01-02", status: "done", position: 1 },
  { id: "t3", milestone_id: "ms2", assignee_member_id: "m1", title: "C", description: null, start_date: "2027-01-10", end_date: "2027-01-12", status: "todo", position: 1 },
];

function source(overrides: Partial<PlanSource> = {}): PlanSource {
  return {
    currentUserId: vi.fn().mockResolvedValue("u2"),
    project: vi.fn().mockResolvedValue(project),
    members: vi.fn().mockResolvedValue([leader, dev]),
    milestones: vi.fn().mockResolvedValue(milestones),
    tasks: vi.fn().mockResolvedValue(tasks),
    ...overrides,
  };
}

describe("loadPlan", () => {
  it("returns the plan for a member, with milestones and tasks ordered", async () => {
    const result = await loadPlan(source(), "p1");
    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(result.viewer.id).toBe("m2");
    expect(result.plan.milestones.map((m) => m.title)).toEqual(["First", "Second"]);
    expect(result.plan.milestones[0].tasks.map((t) => t.title)).toEqual(["A", "B"]);
  });

  it("returns unauthenticated when nobody is logged in", async () => {
    expect(await loadPlan(source({ currentUserId: vi.fn().mockResolvedValue(null) }), "p1")).toEqual({
      status: "unauthenticated",
    });
  });

  it("returns not_found when the project is missing or hidden by RLS", async () => {
    expect(await loadPlan(source({ project: vi.fn().mockResolvedValue(null) }), "p1")).toEqual({
      status: "not_found",
    });
  });

  it("returns not_found for a user who is not a member (same as missing)", async () => {
    const outsider = source({ currentUserId: vi.fn().mockResolvedValue("someone-else") });
    expect(await loadPlan(outsider, "p1")).toEqual({ status: "not_found" });
  });

  it("returns a generic error when a read throws", async () => {
    const broken = source({ tasks: vi.fn().mockRejectedValue(new Error("boom")) });
    expect(await loadPlan(broken, "p1")).toEqual({ status: "error", message: LOAD_ERROR_MESSAGE });
  });
});

describe("groupTasks", () => {
  it("returns an empty list of tasks for a milestone with none", () => {
    const grouped = groupTasks(milestones, []);
    expect(grouped.every((m) => m.tasks.length === 0)).toBe(true);
  });
});
