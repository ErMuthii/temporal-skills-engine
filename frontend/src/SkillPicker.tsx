import { useId, useState } from "react";

export interface TechnologyTerm {
  id: string;
  name: string;
  category?: string;
  aliases?: string[];
}

export default function SkillPicker({
  terms,
  value,
  onChange,
}: {
  terms: TechnologyTerm[];
  value: string;
  onChange: (value: string) => void;
}) {
  const [query, setQuery] = useState("");
  const hintId = useId();
  const search = query.trim().toLocaleLowerCase();
  const matches = terms.filter((term) =>
    [term.name, term.id, term.category ?? "", ...(term.aliases ?? [])].some(
      (text) => text.toLocaleLowerCase().includes(search),
    ),
  );
  // Filtering must never clear a previously chosen mapping.
  const visible = terms.filter(
    (term) => term.id === value || matches.includes(term),
  );

  return (
    <div className="skill-picker">
      <label>
        Search technologies and aliases
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="e.g. ReactJS, C++, ORM"
          aria-describedby={hintId}
        />
      </label>
      <label>
        Normalized skill
        <select
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">Choose a mapping…</option>
          {visible.map((term) => (
            <option key={term.id} value={term.id}>
              {term.name}
              {term.category ? ` · ${term.category}` : ""}
            </option>
          ))}
          <option value="unmapped">Unmapped — curate later</option>
        </select>
      </label>
      <small id={hintId} role="status">
        {matches.length === 0
          ? "No matching technology. Keep the source phrase as Unmapped — curate later."
          : `${matches.length} matching technologies. Your selected mapping stays available.`}
      </small>
    </div>
  );
}
