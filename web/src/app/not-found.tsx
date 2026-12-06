import Link from "next/link";
import { Logo } from "@/components/icons";

export default function NotFound() {
  return (
    <main id="main" className="mx-auto max-w-xl px-6 py-24 text-center">
      <Logo size={32} className="mx-auto text-lane" />
      <h1 className="mt-4 text-[24px] font-bold text-ink">Not found</h1>
      <p className="mt-2 text-[14px] text-ink-2">
        Nothing lives at this address. The project or run may not exist, or the link may be incomplete.
      </p>
      <Link href="/" className="mt-6 inline-block rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper">
        Go to projects
      </Link>
    </main>
  );
}
