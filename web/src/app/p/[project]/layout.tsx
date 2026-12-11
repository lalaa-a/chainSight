import { Suspense } from "react";
import { Skeleton } from "@/components/page";
import { ProjectShell } from "@/components/shell/project-shell";
import { Sidebar, SidebarFrame } from "@/components/shell/sidebar";
import { TopBar, TopBarFrame } from "@/components/shell/top-bar";
import { sampleParams } from "@/lib/api/client";

export async function generateStaticParams() {
  return sampleParams.projects();
}

export default function ProjectLayout({ children, params }: LayoutProps<"/p/[project]">) {
  return (
    <ProjectShell>
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      {/* params are awaited inside the boundaries so unknown projects still get a static shell */}
      <Suspense
        fallback={
          <SidebarFrame>
            <Skeleton className="mx-2.5 mt-5 h-5 w-36" />
          </SidebarFrame>
        }
      >
        <Sidebar params={params} />
      </Suspense>
      <div className="project-content min-w-0">
        <Suspense fallback={<TopBarFrame />}>
          <TopBar params={params} />
        </Suspense>
        <main id="main" tabIndex={-1} className="mx-auto max-w-[1280px] px-4 pb-20 pt-6 outline-none lg:px-8 lg:pt-8">
          {children}
        </main>
      </div>
    </ProjectShell>
  );
}
