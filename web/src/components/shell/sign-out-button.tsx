import { signOut } from "@/lib/api/session";

/** Ends the session: the API's in live mode, the demo account's in the sample-data demo. */
export function SignOutButton() {
  return (
    <form action={signOut}>
      <button type="submit" className="whitespace-nowrap rounded-md px-2 py-1 text-[12.5px] font-semibold text-ink-2 hover:text-ink">
        Sign out
      </button>
    </form>
  );
}
