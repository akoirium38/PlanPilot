"use client";

import { useParams } from "next/navigation";
import { PlanView } from "@/components/plan-view";

// Reads the project id from the URL on the client, so the route can prerender
// its shell and the plan loads in the browser (Supabase reads run there anyway).
export function ProjectPlanRoute() {
  const { id } = useParams<{ id: string }>();
  return <PlanView projectId={id} />;
}
