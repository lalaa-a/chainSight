export default function RunNotFound() {
  return (
    <div className="rounded-xl border border-dashed border-rule bg-paper px-6 py-12 text-center">
      <h1 className="text-[20px] font-bold text-ink">No run with this trace id</h1>
      <p className="mx-auto mt-1 max-w-[56ch] text-[13.5px] text-ink-2">
        Check the id, or find the run in the list. Runs older than the project&apos;s retention period are deleted.
      </p>
      {/* "." resolves to this project's runs list */}
      <a href="." className="mt-4 inline-block rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper">
        Back to runs
      </a>
    </div>
  );
}
