import { useState, type FormEvent } from "react";
import { CheckCircle2, Lock, X } from "lucide-react";
import { submitVault } from "../api";
import type { SealedVaultSummary, SecretVault } from "../types";

interface VaultFormModalProps {
  roomId: string;
  isOpen: boolean;
  existingVaults: SealedVaultSummary[];
  onClose: () => void;
  onSealed: (summary: SealedVaultSummary) => void;
}

function buildUniqueUserId(
  displayName: string,
  existingVaults: SealedVaultSummary[]
): string {
  const base =
    displayName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "member";
  const taken = new Set(existingVaults.map((v) => v.user_id));
  if (!taken.has(base)) return base;
  let counter = 2;
  while (taken.has(`${base}-${counter}`)) {
    counter += 1;
  }
  return `${base}-${counter}`;
}

function parseCsvList(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export default function VaultFormModal({
  roomId,
  isOpen,
  existingVaults,
  onClose,
  onSealed,
}: VaultFormModalProps) {
  const [displayName, setDisplayName] = useState("");
  const [maxBudget, setMaxBudget] = useState("");
  const [dealbreakers, setDealbreakers] = useState("");
  const [preferences, setPreferences] = useState("");
  const [secretNotes, setSecretNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sealedName, setSealedName] = useState<string | null>(null);

  if (!isOpen) return null;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSealedName(null);

    const cleanedName = displayName.trim();
    const parsedBudget = Number(maxBudget);
    if (!cleanedName) {
      setError("Enter a display name.");
      return;
    }
    if (!Number.isFinite(parsedBudget) || parsedBudget < 0) {
      setError("Enter a valid budget in INR (0 or higher).");
      return;
    }

    const userId = buildUniqueUserId(cleanedName, existingVaults);
    const vault: SecretVault = {
      user_id: userId,
      display_name: cleanedName,
      max_budget_inr: Math.round(parsedBudget),
      hard_dealbreakers: parseCsvList(dealbreakers),
      soft_preferences: parseCsvList(preferences),
      secret_notes: secretNotes.trim(),
    };

    setSubmitting(true);
    try {
      const res = await submitVault(roomId, vault);
      // Clear all secret fields immediately so sensitive constraints never linger on screen.
      setDisplayName("");
      setMaxBudget("");
      setDealbreakers("");
      setPreferences("");
      setSecretNotes("");
      setSealedName(res.display_name);
      onSealed({
        user_id: res.user_id,
        display_name: res.display_name,
        vault_locked: true,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not seal vault.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="vault-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/50 p-4"
    >
      <div className="w-full max-w-lg rounded-xl border border-sand bg-ivory p-6">
        <div className="mb-5 flex items-start justify-between gap-4">
          <div>
            <p className="mb-1 inline-flex items-center gap-1.5 font-mono text-xs font-medium uppercase tracking-wider text-sage">
              <Lock className="h-3.5 w-3.5" />
              Isolated Secret Vault
            </p>
            <h2
              id="vault-modal-title"
              className="font-serif text-2xl font-semibold text-ink"
            >
              Seal Private Constraints
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close vault form"
            className="rounded-md p-1.5 text-ink/60 transition-colors hover:bg-cream hover:text-ink"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {sealedName && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-sage/30 bg-sage-soft px-3.5 py-2.5 text-sm font-medium text-sage">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            Vault sealed for {sealedName}. Form cleared for privacy.
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-clay/60 bg-clay-soft px-3.5 py-2.5 text-sm font-medium text-clay-dark"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="vault-name"
                className="mb-1 block text-xs font-semibold uppercase tracking-wider text-ink/70"
              >
                Display Name
              </label>
              <input
                id="vault-name"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="e.g., Arjun"
                className="w-full rounded-lg border border-sand bg-cream px-3 py-2 text-[15px] text-ink placeholder:text-ink/40"
                required
              />
            </div>

            <div>
              <label
                htmlFor="vault-budget"
                className="mb-1 block text-xs font-semibold uppercase tracking-wider text-ink/70"
              >
                Max Budget (₹ / person)
              </label>
              <input
                id="vault-budget"
                type="number"
                min={0}
                step={50}
                value={maxBudget}
                onChange={(e) => setMaxBudget(e.target.value)}
                placeholder="2500"
                className="w-full rounded-lg border border-sand bg-cream px-3 py-2 font-mono text-[15px] text-ink placeholder:text-ink/40"
                required
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="vault-dealbreakers"
              className="mb-1 block text-xs font-semibold uppercase tracking-wider text-ink/70"
            >
              Hard Dealbreakers (comma-separated)
            </label>
            <input
              id="vault-dealbreakers"
              type="text"
              value={dealbreakers}
              onChange={(e) => setDealbreakers(e.target.value)}
              placeholder="no overnight stay, pure veg"
              className="w-full rounded-lg border border-sand bg-cream px-3 py-2 text-[15px] text-ink placeholder:text-ink/40"
            />
          </div>

          <div>
            <label
              htmlFor="vault-preferences"
              className="mb-1 block text-xs font-semibold uppercase tracking-wider text-ink/70"
            >
              Soft Preferences (comma-separated)
            </label>
            <input
              id="vault-preferences"
              type="text"
              value={preferences}
              onChange={(e) => setPreferences(e.target.value)}
              placeholder="beach vibe, photography"
              className="w-full rounded-lg border border-sand bg-cream px-3 py-2 text-[15px] text-ink placeholder:text-ink/40"
            />
          </div>

          <div>
            <label
              htmlFor="vault-notes"
              className="mb-1 block text-xs font-semibold uppercase tracking-wider text-ink/70"
            >
              Private Notes (optional)
            </label>
            <textarea
              id="vault-notes"
              rows={2}
              value={secretNotes}
              onChange={(e) => setSecretNotes(e.target.value)}
              placeholder="saving for laptop"
              className="w-full rounded-lg border border-sand bg-cream px-3 py-2 text-[15px] text-ink placeholder:text-ink/40"
            />
          </div>

          <div className="flex flex-wrap items-center justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-sand px-4 py-2 text-sm font-medium text-ink/80 transition-colors hover:bg-cream"
            >
              Done
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-lg bg-clay px-5 py-2 text-sm font-semibold text-ink transition-colors hover:bg-[#dc7c5f] disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Lock className="h-4 w-4" />
              {submitting ? "Sealing…" : "Seal Vault"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
