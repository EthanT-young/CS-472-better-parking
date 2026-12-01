import { permitLabels } from "@/lib/permits";
import type { Permit } from "@/types/parking";

type PermitSwitchProps = {
  value: Permit;
  onChange: (permit: Permit) => void;
};

const permits: Permit[] = ["student", "staff", "all"];

export default function PermitSwitch({ value, onChange }: PermitSwitchProps) {
  return (
    <fieldset>
      <legend className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-600">
        I park as
      </legend>

      {/* Three across normally; stacks when large text would clip the labels. */}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,5.5rem),1fr))] gap-1 rounded-xl bg-slate-200 p-1">
        {permits.map((permit) => (
          <button
            key={permit}
            type="button"
            onClick={() => onChange(permit)}
            aria-pressed={value === permit}
            className="min-h-11 rounded-lg text-sm font-semibold text-slate-700 transition hover:bg-white/70 aria-pressed:bg-slate-900 aria-pressed:text-white aria-pressed:shadow-sm"
          >
            {permitLabels[permit]}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
