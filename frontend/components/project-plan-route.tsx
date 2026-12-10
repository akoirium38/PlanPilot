"use client";

import { useParams } from "next/navigation";
import { ChatHistory } from "@/components/chat-history";
import { PlanView } from "@/components/plan-view";

// Reads the project id from the URL on the client, so the route can prerender
// its shell and the data loads in the browser (Supabase reads run there anyway).
export function ProjectPlanRoute() {
  const { id } = useParams<{ id: string }>();
  return (
    <>
      <PlanView projectId={id} />
      <ChatHistory projectId={id} />
    </>
  );
}
