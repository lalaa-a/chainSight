import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Skeleton } from "@/components/page";
import { Logo } from "@/components/icons";
import { SignInForm } from "@/components/shell/sign-in-form";
import { ThemeSwitch } from "@/components/shell/theme-switch";
import { API_MODE } from "@/lib/api/client";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <div className="min-h-dvh">
      <header className="flex items-center gap-3 border-b border-rule px-4 py-3 sm:px-6">
        <span className="flex items-center gap-2 text-[15px] font-bold tracking-tight text-ink">
          <Logo className="text-lane" />
          ChainSight
        </span>
        <span className="ml-auto">
          <ThemeSwitch />
        </span>
      </header>
      <main id="main" className="mx-auto max-w-sm px-6 py-16">
        <h1 className="text-[24px] font-bold leading-tight tracking-tight text-ink">Sign in</h1>
        {API_MODE === "live" ? (
          <>
            <p className="mb-6 mt-1 text-[14px] text-ink-2">Use the account your ChainSight admin created for you.</p>
            <Suspense fallback={<Skeleton className="h-56 w-full" />}>
              <Form searchParams={searchParams} />
            </Suspense>
          </>
        ) : (
          <p className="mt-2 text-[14px] text-ink-2">
            This prototype runs on sample data, so there is nothing to sign in to.{" "}
            <Link href="/" className="font-semibold text-link underline">
              Open the projects
            </Link>
            .
          </p>
        )}
      </main>
    </div>
  );
}

async function Form({ searchParams }: { searchParams: PageProps<"/login">["searchParams"] }) {
  const next = (await searchParams).next;
  return <SignInForm next={typeof next === "string" ? next : "/"} />;
}
