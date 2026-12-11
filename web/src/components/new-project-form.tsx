"use client";

import { useActionState, useState } from "react";
import { createProject, type NewProjectState } from "@/lib/api/project-actions";
import { field, primary } from "./settings/form-styles";

/** "Acme Support Agents" -> "acme-support-agents": the slug the API accepts. */
function slugify(name: string): string {
  return name
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/, "");
}

export function NewProjectForm() {
  const [state, action, pending] = useActionState<NewProjectState, FormData>(createProject, { error: null, values: null });
  const [name, setName] = useState(state.values?.name ?? "");
  const [slug, setSlug] = useState(state.values?.slug ?? "");
  const [slugEdited, setSlugEdited] = useState(false);

  return (
    <form action={action} className="grid max-w-2xl gap-3 rounded-xl border border-rule bg-paper p-5 sm:grid-cols-2">
      <label className="text-[13px] font-semibold text-ink">
        Name
        <input
          name="name"
          required
          maxLength={80}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            if (!slugEdited) setSlug(slugify(e.target.value));
          }}
          placeholder="Acme support agents"
          className={field}
        />
      </label>
      <label className="text-[13px] font-semibold text-ink">
        Slug
        <input
          name="slug"
          required
          pattern="[a-z0-9][a-z0-9\-]{1,38}[a-z0-9]"
          value={slug}
          onChange={(e) => {
            setSlug(e.target.value);
            setSlugEdited(true);
          }}
          aria-describedby="slug-hint"
          className={`${field} font-mono text-[12.5px]`}
        />
        <span id="slug-hint" className="mt-1 block text-[12px] font-normal text-ink-3">
          In the project&apos;s address; it cannot be changed later.
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
        <button type="submit" disabled={pending} className={primary}>
          {pending ? "Creating…" : "Create project"}
        </button>
        {state.error && (
          <p role="alert" className="text-[13px] text-bad">
            {state.error}
          </p>
        )}
      </div>
    </form>
  );
}
