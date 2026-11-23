import { Button } from "@/components/ui/button";
import { ReviewField } from "./components/ReviewField";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { Input } from "@/components/ui/input";
import { useCallback, useEffect, useRef, useState } from "react";
import SkillPicker, { type TechnologyTerm } from "./SkillPicker";
import SkillCuration from "./SkillCuration";
import { useDraftProtection, useReviewConfirmation } from "./draftProtection";
import {
  WorkspaceEmpty,
  WorkspaceLoading,
  WorkspaceNotice,
} from "./components/WorkspaceFeedback";
import { queueName, queueUrl, type ReviewQueue } from "./reviewQueue";
import { useApiFetch, type ApiFetch } from "./authApi";
import { ReviewProgress } from "./components/ReviewProgress";

type Requirement = "required" | "preferred" | "mentioned" | "unclear";
type Decision = "annotated" | "no_explicit_skills" | "deferred";

interface Mention {
  start_char: number;
  end_char: number;
  surface: string;
  skill_id: string | null;
  unmapped_label: string | null;
  requirement: Requirement;
}

interface MentionDraft extends Omit<Mention, "skill_id"> {
  mapping: string;
}

interface SkillLabel {
  decision: Decision;
  mentions: Mention[];
  review_method?: "manual" | "assisted";
  suggestion_run_id?: string | null;
}

interface SuggestedMention extends Mention {
  model_score: number | null;
  entity_label: string;
  origin?: "model" | "taxonomy_match";
}

interface SuggestionProposal {
  vacancy_key: string;
  run_id: string;
  model_id: string;
  model_revision: string;
  suggestions: SuggestedMention[];
}

interface SkillItem {
  vacancy_key: string;
  source_message_index: number;
  title: string;
  description_text: string;
  observed_at: string | null;
  market_scope_basis: string;
  partition: string;
  label: SkillLabel | null;
  blind_pilot?: boolean;
  suggestions_available?: boolean;
}

interface SkillStatus {
  total: number;
  annotated: number;
  no_explicit_skills: number;
  deferred: number;
  pending: number;
}

interface Taxonomy {
  version: string;
  terms: TechnologyTerm[];
}

interface LabelledItem {
  vacancy_key: string;
  source_message_index: number;
  title: string;
  decision: Decision;
}

async function request<T>(fetcher: ApiFetch, url: string, init?: RequestInit): Promise<T> {
  const response = init ? await fetcher(url, init) : await fetcher(url);
  if (!response.ok) {
    let detail = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      // Keep the status-based error.
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export default function SkillWorkspace({
  apiBaseUrl,
  queue = "development",
}: {
  apiBaseUrl: string;
  queue?: ReviewQueue;
}) {
  const apiFetch = useApiFetch();
  const textRef = useRef<HTMLPreElement>(null);
  const activeKeyRef = useRef<string | null>(null);
  const [item, setItem] = useState<SkillItem | null>(null);
  const [status, setStatus] = useState<SkillStatus | null>(null);
  const [taxonomy, setTaxonomy] = useState<Taxonomy | null>(null);
  const [labelled, setLabelled] = useState<LabelledItem[]>([]);
  const [mentions, setMentions] = useState<MentionDraft[]>([]);
  const [selection, setSelection] = useState<Pick<
    Mention,
    "start_char" | "end_char" | "surface"
  > | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [proposal, setProposal] = useState<SuggestionProposal | null>(null);
  const [suggestionRunId, setSuggestionRunId] = useState<string | null>(null);
  const [dismissedSuggestions, setDismissedSuggestions] = useState<number[]>(
    [],
  );
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);
  const [exactPhrase, setExactPhrase] = useState("");
  const [occurrenceIndex, setOccurrenceIndex] = useState(0);
  const confirmReview = useReviewConfirmation();
  useDraftProtection((!!item && hasUnsavedChanges()) || saving);

  const display = useCallback((next: SkillItem | null) => {
    activeKeyRef.current = next?.vacancy_key ?? null;
    setItem(next);
    setSelection(null);
    setExactPhrase("");
    setOccurrenceIndex(0);
    setProposal(null);
    setDismissedSuggestions([]);
    setSuggestionRunId(next?.label?.suggestion_run_id ?? null);
    setMentions(
      next?.label?.mentions.map((mention) => ({
        ...mention,
        mapping: mention.skill_id ?? "unmapped",
      })) ?? [],
    );
  }, []);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextStatus, nextTaxonomy, nextLabelled, nextItem] =
        await Promise.all([
          request<SkillStatus>(apiFetch,
            queueUrl(`${apiBaseUrl}/skill-annotations/status`, queue),
          ),
          request<Taxonomy>(apiFetch, `${apiBaseUrl}/skill-annotations/taxonomy`),
          request<LabelledItem[]>(apiFetch,
            queueUrl(`${apiBaseUrl}/skill-annotations/labelled`, queue),
          ),
          request<SkillItem | null>(apiFetch,
            queueUrl(`${apiBaseUrl}/skill-annotations/next`, queue),
          ),
        ]);
      setStatus(nextStatus);
      setTaxonomy(nextTaxonomy);
      setLabelled(nextLabelled);
      display(nextItem);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load skill review data.",
      );
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl, apiFetch, display, queue]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const openSaved = async (key: string) => {
    if (!key) return;
    if (
      hasUnsavedChanges() &&
      !await confirmReview("Discard unsaved skill changes and open another role?")
    )
      return;
    setError(null);
    setNotice(null);
    try {
      display(
        await request<SkillItem>(apiFetch,
          queueUrl(`${apiBaseUrl}/skill-annotations/items/${key}`, queue),
        ),
      );
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load skill label.",
      );
    }
  };

  const captureSelection = useCallback(() => {
    const root = textRef.current;
    const selected = window.getSelection();
    if (!root || !selected || selected.rangeCount === 0 || selected.isCollapsed)
      return;
    const range = selected.getRangeAt(0);
    if (
      !root.contains(range.startContainer) ||
      !root.contains(range.endContainer)
    )
      return;
    const before = range.cloneRange();
    before.selectNodeContents(root);
    before.setEnd(range.startContainer, range.startOffset);
    const surface = range.toString();
    if (!surface.trim()) return;
    const start = Array.from(before.toString()).length;
    const length = Array.from(surface).length;
    setSelection({ start_char: start, end_char: start + length, surface });
  }, []);

  useEffect(() => {
    // Native selection changes also cover touch handles and releases outside <pre>.
    // Preserve the captured span when clicking a mapping field collapses selection.
    document.addEventListener("selectionchange", captureSelection);
    document.addEventListener("mouseup", captureSelection);
    return () => {
      document.removeEventListener("selectionchange", captureSelection);
      document.removeEventListener("mouseup", captureSelection);
    };
  }, [captureSelection]);

  const phraseMatches: Array<
    Pick<Mention, "start_char" | "end_char" | "surface">
  > = [];
  if (item && exactPhrase.trim()) {
    let from = 0;
    let position = item.description_text.indexOf(exactPhrase, from);
    while (position !== -1) {
      const start = Array.from(item.description_text.slice(0, position)).length;
      phraseMatches.push({
        start_char: start,
        end_char: start + Array.from(exactPhrase).length,
        surface: exactPhrase,
      });
      from = position + exactPhrase.length;
      position = item.description_text.indexOf(exactPhrase, from);
    }
  }

  const addMention = (span = selection) => {
    if (!span) return;
    if (
      mentions.some(
        (mention) =>
          span.start_char < mention.end_char &&
          mention.start_char < span.end_char,
      )
    ) {
      setError("This phrase overlaps an existing skill mention.");
      return;
    }
    const draft: MentionDraft = {
      ...span,
      mapping: "",
      unmapped_label: span.surface,
      requirement: "unclear",
    };
    setMentions((current) =>
      [...current, draft].sort((a, b) => a.start_char - b.start_char),
    );
    setSelection(null);
    setExactPhrase("");
    setOccurrenceIndex(0);
    window.getSelection()?.removeAllRanges();
    setError(null);
  };

  const updateMention = (index: number, patch: Partial<MentionDraft>) => {
    setMentions((current) =>
      current.map((mention, position) =>
        position === index ? { ...mention, ...patch } : mention,
      ),
    );
  };

  const showSuggestions = async () => {
    if (!item) return;
    const key = item.vacancy_key;
    setLoadingSuggestions(true);
    setError(null);
    try {
      const result = await request<{
        state: string;
        proposal?: SuggestionProposal;
      }>(apiFetch,
        queueUrl(
          `${apiBaseUrl}/skill-annotations/items/${item.vacancy_key}/suggestions`,
          queue,
        ),
      );
      if (result.state !== "available" || !result.proposal) {
        throw new Error(
          result.state === "blind_pilot"
            ? "This pilot role is reserved for manual review."
            : "Current suggestions are unavailable. Run make skill-suggest after building the dataset.",
        );
      }
      if (activeKeyRef.current !== key) return;
      if (result.proposal.vacancy_key !== key) {
        throw new Error("Suggestions do not match the current vacancy.");
      }
      setProposal(result.proposal);
      setSuggestionRunId(result.proposal.run_id);
    } catch (caught) {
      if (activeKeyRef.current !== key) return;
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load suggestions.",
      );
    } finally {
      setLoadingSuggestions(false);
    }
  };

  const acceptSuggestion = (suggestion: SuggestedMention, index: number) => {
    if (
      mentions.some(
        (mention) =>
          suggestion.start_char < mention.end_char &&
          mention.start_char < suggestion.end_char,
      )
    ) {
      setError(
        "This suggestion overlaps a mention you already added. Edit the existing mention instead.",
      );
      return;
    }
    const draft: MentionDraft = {
      ...suggestion,
      mapping: suggestion.skill_id ?? "unmapped",
      requirement: "unclear",
    };
    setMentions((current) =>
      [...current, draft].sort((a, b) => a.start_char - b.start_char),
    );
    setDismissedSuggestions((current) => [...current, index]);
    setError(null);
  };

  const save = async (decision: Decision) => {
    if (!item || saving) return;
    if (decision === "annotated" && mentions.length === 0) {
      setError(
        "Select at least one explicit skill phrase, or choose no explicit skills.",
      );
      return;
    }
    if (
      decision === "annotated" &&
      mentions.some(
        (mention) =>
          !mention.mapping ||
          (mention.mapping === "unmapped" && !mention.unmapped_label?.trim()),
      )
    ) {
      setError("Map every mention, or mark it unmapped with a label.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await request(apiFetch,
        queueUrl(
          `${apiBaseUrl}/skill-annotations/items/${item.vacancy_key}/label${item.label ? "?replace=true" : ""}`,
          queue,
        ),
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            review_method: suggestionRunId ? "assisted" : "manual",
            suggestion_run_id: suggestionRunId,
            mentions:
              decision === "annotated"
                ? mentions.map((mention) => ({
                    start_char: mention.start_char,
                    end_char: mention.end_char,
                    surface: mention.surface,
                    skill_id:
                      mention.mapping === "unmapped" ? null : mention.mapping,
                    unmapped_label:
                      mention.mapping === "unmapped"
                        ? mention.unmapped_label?.trim()
                        : null,
                    requirement: mention.requirement,
                  }))
                : [],
          }),
        },
      );
      setNotice(
        decision === "deferred" ? "Vacancy deferred." : "Skill label saved.",
      );
      setItem((current) =>
        current
          ? {
              ...current,
              label: {
                decision,
                suggestion_run_id: suggestionRunId,
                mentions:
                  decision === "annotated"
                    ? mentions.map((mention) => ({
                        start_char: mention.start_char,
                        end_char: mention.end_char,
                        surface: mention.surface,
                        skill_id:
                          mention.mapping === "unmapped"
                            ? null
                            : mention.mapping,
                        unmapped_label:
                          mention.mapping === "unmapped"
                            ? mention.unmapped_label
                            : null,
                        requirement: mention.requirement,
                      }))
                    : [],
              },
            }
          : current,
      );
      await loadQueue();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not save skill label.",
      );
    } finally {
      setSaving(false);
    }
  };

  function hasUnsavedChanges() {
    const saved =
      item?.label?.mentions.map((mention) => ({
        ...mention,
        mapping: mention.skill_id ?? "unmapped",
      })) ?? [];
    const normalize = (rows: MentionDraft[]) =>
      rows.map(
        ({
          start_char,
          end_char,
          surface,
          mapping,
          unmapped_label,
          requirement,
        }) => ({
          start_char,
          end_char,
          surface,
          mapping,
          unmapped_label,
          requirement,
        }),
      );
    return (
      JSON.stringify(normalize(mentions)) !==
        JSON.stringify(normalize(saved)) ||
      suggestionRunId !== (item?.label?.suggestion_run_id ?? null)
    );
  }

  return (
    <section className="review skill-review" aria-label="Private skill review">
      <header className="review__header">
        <div>
          <h1>Mark explicit skills · {queueName(queue)}</h1>
          <p className="review__intro">
            Select exact phrases in human-verified tech vacancies. Do not infer
            skills absent from the text.
          </p>
        </div>
        <ReviewProgress
          done={(status?.annotated ?? 0) + (status?.no_explicit_skills ?? 0)}
          total={status?.total}
          label="verified tech roles complete"
          detail={
            <>
              {status?.pending ?? 0} pending · {status?.deferred ?? 0} deferred
            </>
          }
        />
      </header>
      <div className="review__toolbar skill-review__toolbar">
        <ReviewField>
          Revise a skill label
          <NativeSelect
            value={item?.label ? item.vacancy_key : ""}
            onChange={(event) => void openSaved(event.target.value)}
          >
            <NativeSelectOption value="">Choose a vacancy…</NativeSelectOption>
            {labelled.map((row) => (
              <NativeSelectOption key={row.vacancy_key} value={row.vacancy_key}>
                #{row.source_message_index} · {row.title} · {row.decision}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </ReviewField>
        <Button
          variant="secondary"
          onClick={async () => {
            if (
              !hasUnsavedChanges() ||
              await confirmReview(
                "Discard unsaved skill changes and reload the queue?",
              )
            )
              void loadQueue();
          }}
          type="button"
        >
          Next unreviewed
        </Button>
        <span className="skill-review__version">
          Taxonomy {taxonomy?.version ?? "–"}
        </span>
      </div>
      {!loading && !error && (
        <SkillCuration
          url={queueUrl(`${apiBaseUrl}/skill-annotations/curation`, queue)}
          onReview={(key) => void openSaved(key)}
        />
      )}
      {notice && <WorkspaceNotice>{notice}</WorkspaceNotice>}
      {error && (
        <WorkspaceNotice error>
          {error}
          {error.includes("Local review is unavailable") &&
            " Start the local review backend to continue."}
        </WorkspaceNotice>
      )}
      {loading && (
        <WorkspaceLoading>Loading verified tech roles…</WorkspaceLoading>
      )}
      {!loading && !error && !item && (
        <WorkspaceEmpty
          title={
            queue === "train_pool" && status?.total === 0
              ? "Training roles are not ready yet"
              : "Queue review complete"
          }
        >
          {queue === "train_pool" && status?.total === 0 ? (
            <>
              No verified training tech roles yet. Review training emails first,
              then run <code>make build-training-dataset</code> and reload.
            </>
          ) : (
            <>
              No unreviewed tech roles remain. You can revise a saved label
              above.
            </>
          )}
        </WorkspaceEmpty>
      )}
      {item && !loading && (
        <div className="review__columns">
          <article className="source-card">
            <div className="source-card__header">
              <h3>{item.title}</h3>
              <p>
                Observed{" "}
                {item.observed_at
                  ? new Date(item.observed_at).toLocaleDateString()
                  : "date unknown"}{" "}
                · {item.partition}
              </p>
              <p className="source-card__hint">
                Highlight one exact skill phrase, then choose Add mention.
                Repeat for every skill in this vacancy. If highlighting does not
                work, use the exact-phrase input in the labels panel.
              </p>
            </div>
            <pre
              className="skill-review__text"
              ref={textRef}
              onMouseUp={captureSelection}
              onKeyUp={captureSelection}
              tabIndex={0}
              aria-label="Verified vacancy text"
            >
              {item.description_text}
            </pre>
          </article>
          <section className="label-card" aria-label="Skill labels">
            <div className="label-card__header">
              <h3>
                {item.label ? "Revise skill label" : "Label this vacancy"}
              </h3>
              <p>
                Offsets are exact Unicode character positions in the verified
                vacancy text.
              </p>
            </div>
            <div className="skill-review__editor">
              <div className="skill-review__suggestions">
                <h4>Model suggestions</h4>
                {item.blind_pilot ? (
                  <p>
                    This is one of five pilot roles. Label its skills manually
                    so we can check the model independently.
                  </p>
                ) : !proposal ? (
                  <>
                    <p>
                      Suggestions stay hidden until you choose to view them.
                      Check the full description for missed skills.
                    </p>
                    <Button
                      variant="outline"
                      type="button"
                      disabled={
                        !item.suggestions_available || loadingSuggestions
                      }
                      onClick={() => void showSuggestions()}
                    >
                      {loadingSuggestions
                        ? "Loading suggestions…"
                        : "Show model suggestions"}
                    </Button>
                    {!item.suggestions_available && (
                      <p>
                        No current proposals are loaded for this role. Run{" "}
                        <code>make skill-suggest</code> in the project folder,
                        then refresh this page. If proposals already exist,
                        regenerate with <code>make skill-suggest FORCE=1</code>.
                      </p>
                    )}
                  </>
                ) : (
                  <>
                    <p>
                      Viewing suggestions marks this review as assisted.
                      Proposals combine model spans and vocabulary matches;
                      neither is a verified label. Model scores are not measured
                      accuracy.
                    </p>
                    {proposal.suggestions.length === 0 && (
                      <p>
                        No model suggestions. Review the full description for
                        explicit skills.
                      </p>
                    )}
                    {proposal.suggestions.map(
                      (suggestion, index) =>
                        !dismissedSuggestions.includes(index) && (
                          <div
                            className="skill-review__proposal"
                            key={`${suggestion.start_char}-${suggestion.end_char}`}
                          >
                            <strong>“{suggestion.surface}”</strong>
                            <small>
                              {suggestion.origin === "taxonomy_match"
                                ? "Vocabulary match · no model score"
                                : `Model span score ${suggestion.model_score?.toFixed(2) ?? "unavailable"}`}{" "}
                              · {suggestion.skill_id ?? "Unmapped"}
                            </small>
                            <div>
                              <Button
                                variant="outline"
                                type="button"
                                onClick={() =>
                                  acceptSuggestion(suggestion, index)
                                }
                              >
                                Add suggestion
                              </Button>
                              <Button
                                variant="link"
                                size="sm"
                                type="button"
                                onClick={() =>
                                  setDismissedSuggestions((current) => [
                                    ...current,
                                    index,
                                  ])
                                }
                              >
                                Dismiss
                              </Button>
                            </div>
                          </div>
                        ),
                    )}
                    <small>{proposal.model_id}</small>
                  </>
                )}
              </div>
              <div className="skill-review__selection">
                <span>
                  {selection
                    ? `Selected: “${selection.surface}” (${selection.start_char}–${selection.end_char})`
                    : mentions.length > 0
                      ? "Highlight the next skill phrase in the vacancy text to add another mention."
                      : "Highlight a skill phrase in the vacancy text to enable Add mention."}
                </span>
                <Button
                  variant="outline"
                  disabled={!selection}
                  onClick={() => addMention()}
                  type="button"
                >
                  Add mention
                </Button>
              </div>
              <div className="skill-review__phrase-entry">
                <ReviewField>
                  Find exact skill phrase
                  <Input
                    value={exactPhrase}
                    onChange={(event) => {
                      setExactPhrase(event.target.value);
                      setOccurrenceIndex(0);
                    }}
                    placeholder="Type the phrase exactly as shown, e.g. Python"
                    aria-describedby="skill-phrase-hint"
                  />
                </ReviewField>
                <p id="skill-phrase-hint" role="status">
                  {!exactPhrase.trim()
                    ? "Alternative to highlighting. Only phrases present in this vacancy can be added."
                    : phraseMatches.length === 0
                      ? "No exact match. Check spelling, capitalization and spaces in the source text."
                      : `${phraseMatches.length} exact ${phraseMatches.length === 1 ? "occurrence" : "occurrences"} found.`}
                </p>
                {phraseMatches.length > 1 && (
                  <ReviewField>
                    Source occurrence
                    <NativeSelect
                      value={occurrenceIndex}
                      onChange={(event) =>
                        setOccurrenceIndex(Number(event.target.value))
                      }
                    >
                      {phraseMatches.map((match, index) => (
                        <NativeSelectOption
                          key={match.start_char}
                          value={index}
                        >
                          Occurrence {index + 1} · characters {match.start_char}
                          –{match.end_char}
                        </NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </ReviewField>
                )}
                <Button
                  variant="outline"
                  type="button"
                  disabled={!phraseMatches[occurrenceIndex]}
                  onClick={() => addMention(phraseMatches[occurrenceIndex])}
                >
                  Add exact phrase
                </Button>
              </div>
              <p className="skill-review__mention-count" role="status">
                {mentions.length}{" "}
                {mentions.length === 1 ? "mention" : "mentions"} added to this
                vacancy. Add all explicit skills before saving.
              </p>
              {mentions.map((mention, index) => (
                <div
                  className="role-card"
                  key={`${mention.start_char}-${mention.end_char}`}
                >
                  <div className="role-card__title">
                    <strong>“{mention.surface}”</strong>
                    <Button
                      variant="link"
                      size="sm"
                      onClick={() =>
                        setMentions((current) =>
                          current.filter((_, position) => position !== index),
                        )
                      }
                      type="button"
                    >
                      Remove
                    </Button>
                  </div>
                  <small>
                    Characters{" "}
                    <span className="data-offset">
                      {mention.start_char}–{mention.end_char}
                    </span>
                  </small>
                  <SkillPicker
                    terms={taxonomy?.terms ?? []}
                    value={mention.mapping}
                    onChange={(mapping) => updateMention(index, { mapping })}
                  />
                  {mention.mapping === "unmapped" && (
                    <ReviewField>
                      Unmapped term
                      <Input
                        value={mention.unmapped_label ?? ""}
                        onChange={(event) =>
                          updateMention(index, {
                            unmapped_label: event.target.value,
                          })
                        }
                      />
                    </ReviewField>
                  )}
                  <ReviewField>
                    How is it requested?
                    <NativeSelect
                      value={mention.requirement}
                      onChange={(event) =>
                        updateMention(index, {
                          requirement: event.target.value as Requirement,
                        })
                      }
                    >
                      <NativeSelectOption value="unclear">
                        Unclear
                      </NativeSelectOption>
                      <NativeSelectOption value="required">
                        Required
                      </NativeSelectOption>
                      <NativeSelectOption value="preferred">
                        Preferred
                      </NativeSelectOption>
                      <NativeSelectOption value="mentioned">
                        Mentioned, not specified
                      </NativeSelectOption>
                    </NativeSelect>
                  </ReviewField>
                </div>
              ))}
            </div>
            <div className="label-card__actions">
              <Button
                variant="default"
                disabled={saving}
                onClick={() => void save("annotated")}
                type="button"
              >
                {saving ? "Saving…" : "Save mentions & next"}
              </Button>
              <Button
                variant="outline"
                disabled={saving}
                onClick={() => void save("no_explicit_skills")}
                type="button"
              >
                No explicit skills
              </Button>
              <Button
                variant="secondary"
                disabled={saving}
                onClick={() => void save("deferred")}
                type="button"
              >
                Defer
              </Button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
