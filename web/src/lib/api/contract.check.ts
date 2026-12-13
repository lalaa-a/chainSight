/**
 * Contract check (ADR-0011): the hand-written types the screens use must equal the types generated from the
 * server's OpenAPI document (`npm run gen:api` writes generated.ts from docs/api/openapi.json). Type-only: `tsc`
 * fails on any difference in either direction. Nothing imports this file.
 */
import type { components } from "./generated";
import type * as T from "./types";

type S = components["schemas"];
type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
// Assignability both ways misses a field that is optional on one side and absent on the other: compare keys too.
// Nested objects are compared through their own entry below; inline ones only by assignability.
// Blind spot: an object keyed by an enum (AgentPermissions.credential_kinds) arrives as a string-keyed map,
// because openapi-typescript drops `propertyNames`; its keys stay tied through CredentialView.kind's enum.
type Matches<A, B> = Same<A, B> extends true ? Same<keyof A, keyof B> : false;
type Assert<_ extends true> = never;

export type PrincipalMatches = Assert<Matches<T.Principal, S["Principal"]>>;
export type CredentialViewMatches = Assert<Matches<T.CredentialView, S["CredentialView"]>>;
export type ClaimedEffectMatches = Assert<Matches<T.ClaimedEffect, S["ClaimedEffect"]>>;
export type StepCountsMatches = Assert<Matches<T.StepCounts, S["StepCounts"]>>;
export type FindingCountsMatches = Assert<Matches<T.FindingCounts, S["FindingCounts"]>>;
// Only concrete response models appear in OpenAPI; the list item exposes every shared summary field.
export type RunSummaryMatches = Assert<Matches<T.RunSummary, Omit<S["RunListItem"], "finding_items">>>;
export type TopFindingMatches = Assert<Matches<T.TopFinding, S["TopFinding"]>>;
export type RunListItemMatches = Assert<Matches<T.RunListItem, S["RunListItem"]>>;
export type RunsPageMatches = Assert<Matches<T.RunsPage, S["RunsPage"]>>;
export type ChainNodeMatches = Assert<Matches<T.ChainNode, S["ChainNode"]>>;
export type HopSummaryMatches = Assert<Matches<T.HopSummary, S["HopSummary"]>>;
export type StepSummaryMatches = Assert<Matches<T.StepSummary, S["StepSummary"]>>;
export type ClaimMatches = Assert<Matches<T.Claim, S["Claim"]>>;
export type FindingMatches = Assert<Matches<T.Finding, S["Finding"]>>;
export type RunDetailMatches = Assert<Matches<T.RunDetail, S["RunDetail"]>>;
export type ExchangeMatches = Assert<Matches<T.Exchange, S["Exchange"]>>;
export type HopDetailMatches = Assert<Matches<T.HopDetail, S["HopDetail"]>>;
export type InvocationMatches = Assert<Matches<T.Invocation, S["Invocation"]>>;
export type AgentAttemptMatches = Assert<Matches<T.AgentAttempt, S["AgentAttempt"]>>;
export type StepDetailMatches = Assert<Matches<T.StepDetail, S["StepDetail"]>>;
export type AgentPermissionsMatches = Assert<Matches<T.AgentPermissions, S["AgentPermissions"]>>;
export type PermissionsReportMatches = Assert<Matches<T.PermissionsReport, S["PermissionsReport"]>>;
export type MeMatches = Assert<Matches<T.Me, S["Me"]>>;
export type ProjectSummaryMatches = Assert<Matches<T.ProjectSummary, S["ProjectSummary"]>>;
export type ProjectSettingsMatches = Assert<Matches<T.ProjectSettings, S["ProjectSettings"]>>;
export type ApiKeyMatches = Assert<Matches<T.ApiKey, S["ApiKey"]>>;
export type CreatedApiKeyMatches = Assert<Matches<T.CreatedApiKey, S["CreatedApiKey"]>>;
export type SetupStatusMatches = Assert<Matches<T.SetupStatus, S["SetupStatus"]>>;
