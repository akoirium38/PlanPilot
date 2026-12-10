import { Suspense } from "react";
import { ProjectPlanRoute } from "@/components/project-plan-route";

export default function ProjectPage() {
  return (
    <main>
      <Suspense fallback={<p>Loading plan...</p>}>
        <ProjectPlanRoute />
      </Suspense>
    </main>
  );
}
