import { API_MODE } from "@/lib/api/client";
import { signOut } from "@/lib/api/session";

/** Live mode only: mock mode has no session. */
export function SignOutButton() {
  if (API_MODE !== "live") return null;
  return (
    <form action={signOut}>
      <button type="submit" className="whitespace-nowrap rounded-md px-2 py-1 text-[12.5px] font-semibold text-ink-2 hover:text-ink">
        Sign out
      </button>
    </form>
  );
}
