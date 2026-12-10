import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PlanView } from "@/components/plan-view";
import type { PlanSource } from "@/lib/plan/load";
import type { Member, Milestone, Project, Task } from "@/lib/plan/types";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

const project: Project = {
  id: "p1",
  name: "Demo project",
  description: "A description",
  goals: "Ship it",
  deadline: "2027-01-31",
  plan_status: "ready",
};

const leader: Member = { id: "m1", user_id: "u1", display_name: "Lee", team_role: "BE", role: "leader" };
const dev: Member = { id: "m2", user_id: "u2", display_name: "Dev", team_role: "FE", role: "member" };

const milestone: Milestone = {
  id: "ms1",
  title: "Sprint one",
  description: null,
  start_date: "2027-01-01",
  end_date: "2027-01-15",
  position: 1,
};

const tasks: Task[] = [
  { id: "t1", milestone_id: "ms1", assignee_member_id: "m2", title: "Build login page", description: null, start_date: "2027-01-01", end_date: "2027-01-03", status: "todo", position: 1 },
  { id: "t2", milestone_id: "ms1", assignee_member_id: "m1", title: "Set up DB", description: null, start_date: "2027-01-02", end_date: "2027-01-04", status: "done", position: 2 },
];

function fakeSource(userId: string | null, data: { members?: Member[]; tasks?: Task[]; project?: Project | null } = {}): PlanSource {
  return {
    currentUserId: async () => userId,
    project: async () => (data.project === undefined ? project : data.project),
    members: async () => data.members ?? [leader, dev],
    milestones: async () => [milestone],
    tasks: async () => data.tasks ?? tasks,
  };
}

describe("PlanView", () => {
  afterEach(() => cleanup());

  it("shows the plan to a member, marks their own task, and shows their role", async () => {
    render(<PlanView projectId="p1" source={fakeSource("u2")} />);

    expect(await screen.findByRole("heading", { name: "Demo project" })).toBeTruthy();
    expect(screen.getByText("Your role:").textContent).toContain("Member");
    expect(screen.getByText("Sprint one")).toBeTruthy();
    expect(screen.getByText("(yours)")).toBeTruthy();
    expect(screen.getByText("Build login page").closest("li")?.textContent).toContain("(yours)");
    expect(screen.getByText("Set up DB").closest("li")?.textContent).not.toContain("(yours)");
  });

  it("shows the leader role", async () => {
    render(<PlanView projectId="p1" source={fakeSource("u1")} />);
    expect(await screen.findByText("Leader")).toBeTruthy();
  });

  it("shows 'Project not found' for a non-member", async () => {
    render(<PlanView projectId="p1" source={fakeSource("stranger")} />);
    expect(await screen.findByText("Project not found.")).toBeTruthy();
  });

  it("redirects to login when nobody is logged in", async () => {
    replace.mockClear();
    render(<PlanView projectId="p1" source={fakeSource(null)} />);
    await screen.findByText("Redirecting to log in...");
    expect(replace).toHaveBeenCalledWith("/login");
  });

  it("shows 'No plan yet' for the leader when there are no tasks", async () => {
    render(
      <PlanView
        projectId="p1"
        source={fakeSource("u1", { tasks: [] })}
      />,
    );
    expect(await screen.findByText("No plan yet.")).toBeTruthy();
  });
});
