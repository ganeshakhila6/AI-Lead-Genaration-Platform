import { MessageCircle, Send, ShieldCheck, Trash2 } from "lucide-react";
import { demoMode } from "../../services/demoData.js";

export default function WhatsAppPanel({
  lead,
  onCreateDraft,
  onSendDraft,
  onRejectDraft,
}) {
  const draft = lead.whatsappDraft;
  const deliveryUncertain = lead.whatsappStatus === "attempted";
  const alreadySent =
    lead.whatsappStatus === "sent" || lead.whatsappStatus === "delivered";

  return (
    <div className="space-y-4">
      <section className="rounded-lg border border-line p-3">
        <div className="flex items-start gap-2">
          <MessageCircle className="mt-0.5 shrink-0 text-emerald-700" size={15} />
          <div className="min-w-0">
            <p className="text-xs font-semibold text-slate-800">
              WhatsApp recipient
            </p>
            <p className="mt-1 break-all text-[11px] text-slate-600">
              {lead.whatsappPhone || "No WhatsApp number recorded"}
            </p>
            <p className="mt-1 text-[10px] leading-4 text-slate-500">
              {lead.whatsappConsent || "WhatsApp opt-in not verified"}
              {lead.whatsappConsentEvidence
                ? ` · Evidence: ${lead.whatsappConsentEvidence}`
                : ""}
            </p>
          </div>
        </div>
      </section>

      {draft ? (
        <section className="overflow-hidden rounded-lg border border-line">
          <div className="border-b border-line bg-slate-50 px-3 py-2.5">
            <p className="text-xs font-semibold text-slate-700">
              Approved template preview
            </p>
            <p className="mt-1 text-[10px] text-slate-500">
              {draft.templateName} · {draft.templateLanguage}
            </p>
          </div>
          <div className="space-y-3 p-3">
            <p className="whitespace-pre-wrap text-xs leading-5 text-slate-700">
              {draft.body}
            </p>
            <div className="flex flex-wrap gap-2 border-t border-line pt-3">
              <button
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-2.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"
                onClick={() => onRejectDraft(lead)}
                type="button"
              >
                <Trash2 size={13} />
                Reject
              </button>
              <button
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-700 px-2.5 text-[10px] font-semibold text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
                disabled={
                  demoMode ||
                  !lead.whatsappEligible ||
                  deliveryUncertain ||
                  alreadySent
                }
                onClick={() => {
                  if (
                    window.confirm(
                      `Send this approved WhatsApp template to ${lead.whatsappPhone}?`,
                    )
                  ) {
                    onSendDraft(lead);
                  }
                }}
                type="button"
              >
                <Send size={13} />
                Approve &amp; Send
              </button>
            </div>
            <p className="flex items-start gap-1.5 text-[10px] leading-4 text-amber-800">
              <ShieldCheck className="mt-0.5 shrink-0" size={12} />
              The backend rechecks opt-in, suppression, template settings, and
              duplicate-send history before sending.
            </p>
          </div>
        </section>
      ) : (
        <section className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-4">
          <p className="text-xs font-semibold text-slate-700">
            No WhatsApp draft
          </p>
          <p className="mt-1 text-[11px] leading-5 text-muted">
            Prepare a preview from your configured, Meta-approved template.
            Sending is available only for a valid WhatsApp number with recorded
            WhatsApp opt-in.
          </p>
          <button
            className="mt-3 inline-flex h-8 items-center gap-2 rounded-lg border border-line bg-white px-3 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            disabled={demoMode || !lead.whatsappEligible}
            onClick={() => onCreateDraft(lead)}
            type="button"
          >
            <MessageCircle size={14} />
            Prepare WhatsApp draft
          </button>
        </section>
      )}
      {lead.whatsappStatus === "sent" && (
        <p className="text-[11px] font-medium text-emerald-700">
          Meta accepted a WhatsApp message for this lead.
        </p>
      )}
      {deliveryUncertain && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">
          Meta did not confirm the delivery outcome. Do not retry until you
          verify the message in Meta.
        </p>
      )}
    </div>
  );
}
