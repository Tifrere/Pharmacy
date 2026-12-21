"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

/* WhatsApp AI : boîte de réception partagée. L'assistant répond aux questions simples
   (disponibilité, prix, horaires) et enregistre des demandes que l'équipe valide.
   Conseil médical, substitution, ordonnance : la conversation passe à un pharmacien. */

type Channel = { id: string; provider: "demo" | "meta" | "twilio"; external_id: string | null; display_phone: string | null; ai_mode: "auto" | "draft" | "off"; pharmacy_info: string | null; is_active: boolean };
type Status = { engine: "claude" | "demo"; model: string | null; channel: Channel; meta_ready: boolean; webhook_path: string };
type ConvRow = {
  id: string; wa_phone: string; contact_name: string | null; status: "ai" | "human" | "closed"; handoff_reason: string | null;
  unread: number; last_message_at: string | null; last_message: { body: string; author: string } | null; pending_requests: number; drafts: number;
};
type Msg = { id: string; direction: "in" | "out"; author: "customer" | "ai" | "staff" | "system"; body: string; status: string; ai_meta: Record<string, any>; created_at: string; staff_name: string | null };
type Req = {
  id: string; conversation_id: string; kind: "reservation" | "renewal" | "callback"; status: string; contact?: string | null;
  items: { name: string; quantity: number; prescription_required: boolean }[]; needs_prescription: boolean; note: string | null; created_at: string; decision_note: string | null;
};
type Conv = { id: string; wa_phone: string; contact_name: string | null; status: ConvRow["status"]; handoff_reason: string | null; messages: Msg[]; requests: Req[] };

const KIND: Record<string, string> = { reservation: tx("Réservation"), renewal: tx("Renouvellement d'ordonnance"), callback: tx("Rappel") };
const STATUS: Record<string, { label: string; cls: string }> = {
  ai: { label: tx("Assistant"), cls: "border-nx-cyan/40 text-nx-cyan" },
  human: { label: tx("Équipe"), cls: "border-nx-amber/50 text-nx-amber" },
  closed: { label: tx("Close"), cls: "border-nx-line text-nx-mute" },
};
const MODE: Record<string, string> = { auto: tx("Réponses automatiques"), draft: tx("Brouillons à valider"), off: tx("Assistant coupé") };
const time = (s: string) => new Date(s).toLocaleString(locale(), { timeZone: "America/Port-au-Prince", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const input = "w-full rounded border border-nx-line bg-nx-bg px-3 py-2 text-sm text-nx-ink outline-none focus:border-nx-cyan";
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";

export default function WhatsappPage() {
  const [st, setSt] = useState<Status | null>(null);
  const [tab, setTab] = useState<"inbox" | "requests">("inbox");
  const [filter, setFilter] = useState("open");
  const [convs, setConvs] = useState<ConvRow[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [conv, setConv] = useState<Conv | null>(null);
  const [pending, setPending] = useState<Req[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const loadList = useCallback(async () => {
    const [c, p] = await Promise.all([
      apiFetch<ConvRow[]>(`/api/v1/whatsapp/conversations${filter ? `?status=${filter}` : ""}`),
      apiFetch<Req[]>("/api/v1/whatsapp/requests?status=pending"),
    ]);
    setConvs(c); setPending(p);
    setSel((cur) => cur ?? c[0]?.id ?? null);
  }, [filter]);
  const loadConv = useCallback(async () => { if (sel) setConv(await apiFetch<Conv>(`/api/v1/whatsapp/conversations/${sel}`)); else setConv(null); }, [sel]);
  const loadStatus = useCallback(() => apiFetch<Status>("/api/v1/whatsapp/status").then(setSt), []);
  const refresh = useCallback(async () => {
    try { await Promise.all([loadList(), loadConv()]); setErr(null); } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, [loadList, loadConv]);

  useEffect(() => { loadStatus().catch((e) => setErr(e.message)); }, [loadStatus]);
  useEffect(() => { refresh(); const t = setInterval(refresh, 5000); return () => clearInterval(t); }, [refresh]);

  async function act(fn: () => Promise<any>) {
    try { await fn(); setErr(null); await refresh(); } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }
  const decide = (r: Req, approve: boolean, note?: string) => act(() =>
    apiFetch(`/api/v1/whatsapp/requests/${r.id}/decide`, { method: "POST", body: JSON.stringify({ approve, note: note || null }) }));

  return (
    <AppShell>
      <div className="flex min-h-screen flex-col gap-4 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Canaux")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("WhatsApp AI")}</h1>
            {st && (
              <p className="text-sm text-nx-mute">
                {st.engine === "claude" ? <>{tx("Assistant : Claude (")}{st.model})</> : <>{tx("Assistant :")} <span className="text-nx-amber">{tx("mode démonstration")}</span> {tx("(aucune clé IA configurée)")}</>}
                {" · "}{st.channel.provider === "demo" ? tx("canal de démonstration") : `WhatsApp ${st.channel.display_phone ?? st.channel.external_id ?? ""}`}
                {" · "}{MODE[st.channel.ai_mode]}
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-lg border border-nx-line p-1 text-sm" role="tablist">
              <button role="tab" aria-selected={tab === "inbox"} onClick={() => setTab("inbox")} className={`rounded px-3 py-1.5 ${tab === "inbox" ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute"}`}>{tx("Conversations")}</button>
              <button role="tab" aria-selected={tab === "requests"} onClick={() => setTab("requests")} className={`rounded px-3 py-1.5 ${tab === "requests" ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute"}`}>
                {tx("Demandes à valider")} {pending.length > 0 && <span className="ml-1 rounded-full bg-nx-amber px-1.5 text-xs text-nx-bg">{pending.length}</span>}
              </button>
            </div>
            <button className={btn} onClick={() => setSettingsOpen(true)}>{tx("Réglages")}</button>
          </div>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}
        <p className="rounded-lg border border-nx-line bg-nx-panel px-4 py-2 text-xs text-nx-mute">
          {tx("L'assistant renseigne disponibilité, prix et horaires, et enregistre des demandes que l'équipe valide. Il ne donne aucun conseil médical, ne propose aucune substitution et ne touche à aucune ordonnance : ces conversations passent à un pharmacien.")}
        </p>

        {tab === "requests" ? (
          <RequestList reqs={pending} onDecide={decide} onOpen={(id) => { setSel(id); setTab("inbox"); }} />
        ) : (
          <div className="grid min-h-[600px] flex-1 gap-4 xl:grid-cols-[300px_1fr_300px]">
            <aside className="space-y-3">
              <select className={input} value={filter} onChange={(e) => setFilter(e.target.value)} aria-label={tx("Filtrer les conversations")}>
                <option value="open">{tx("Ouvertes")}</option><option value="human">{tx("À traiter par l'équipe")}</option>
                <option value="ai">{tx("Avec l'assistant")}</option><option value="closed">{tx("Closes")}</option><option value="">{tx("Toutes")}</option>
              </select>
              <ul className="space-y-2">
                {convs.map((c) => (
                  <li key={c.id}>
                    <button onClick={() => setSel(c.id)}
                            className={`w-full rounded-xl border p-3 text-left text-sm ${c.id === sel ? "border-nx-cyan bg-nx-cyan/10" : "border-nx-line bg-nx-panel hover:border-nx-cyan/50"}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium">{c.contact_name ?? c.wa_phone}</span>
                        <span className={`rounded border px-1.5 text-[10px] ${STATUS[c.status].cls}`}>{STATUS[c.status].label}</span>
                      </div>
                      <div className="mt-1 truncate text-xs text-nx-mute">{c.last_message ? `${c.last_message.author === "customer" ? "" : "↪ "}${c.last_message.body}` : "—"}</div>
                      <div className="mt-1 flex flex-wrap gap-2 text-[10px] text-nx-mute">
                        {c.last_message_at && <span>{time(c.last_message_at)}</span>}
                        {c.unread > 0 && <span className="rounded-full bg-nx-cyan px-1.5 text-nx-bg">{c.unread}</span>}
                        {c.pending_requests > 0 && <span className="text-nx-amber">● {c.pending_requests} demande(s)</span>}
                        {c.drafts > 0 && <span className="text-nx-amber">{tx("● brouillon")}</span>}
                      </div>
                    </button>
                  </li>
                ))}
                {convs.length === 0 && <li className="text-sm text-nx-mute">{tx("Aucune conversation.")}</li>}
              </ul>
              {st?.channel.provider === "demo" && <Simulator onSent={async (id) => { setSel(id); await refresh(); }} onError={setErr} />}
            </aside>

            <Thread conv={conv} onAct={act} />

            <aside className="space-y-3">
              {conv && (
                <div className="space-y-2 rounded-xl border border-nx-line bg-nx-panel p-4 text-sm">
                  <div className="font-medium">{conv.contact_name ?? tx("Client")}</div>
                  <div className="text-nx-mute">{conv.wa_phone}</div>
                  <div><span className={`rounded border px-1.5 text-[11px] ${STATUS[conv.status].cls}`}>{STATUS[conv.status].label}</span></div>
                  {conv.handoff_reason && <p className="text-xs text-nx-amber">▲ {conv.handoff_reason}</p>}
                  <div className="flex flex-wrap gap-2 pt-1">
                    {conv.status !== "human" && <button className={btn} onClick={() => act(() => apiFetch(`/api/v1/whatsapp/conversations/${conv.id}/status`, { method: "POST", body: JSON.stringify({ status: "human" }) }))}>{tx("Reprendre la main")}</button>}
                    {conv.status !== "ai" && <button className={btn} onClick={() => act(() => apiFetch(`/api/v1/whatsapp/conversations/${conv.id}/status`, { method: "POST", body: JSON.stringify({ status: "ai" }) }))}>{tx("Rendre à l'assistant")}</button>}
                    {conv.status !== "closed" && <button className={btn} onClick={() => act(() => apiFetch(`/api/v1/whatsapp/conversations/${conv.id}/status`, { method: "POST", body: JSON.stringify({ status: "closed" }) }))}>{tx("Clore")}</button>}
                  </div>
                </div>
              )}
              {conv && conv.requests.length > 0 && (
                <div className="space-y-2">
                  <div className="text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Demandes")}</div>
                  {conv.requests.map((r) => <RequestCard key={r.id} r={r} onDecide={decide} />)}
                </div>
              )}
            </aside>
          </div>
        )}

        {settingsOpen && st && <SettingsModal st={st} onClose={() => setSettingsOpen(false)} onSaved={async () => { setSettingsOpen(false); await loadStatus(); }} />}
      </div>
    </AppShell>
  );
}

function Thread({ conv, onAct }: { conv: Conv | null; onAct: (fn: () => Promise<any>) => Promise<void> }) {
  const [text, setText] = useState("");
  const [editing, setEditing] = useState<{ id: string; body: string } | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [conv?.messages.length, conv?.id]);
  if (!conv) return <section className="flex items-center justify-center rounded-xl border border-nx-line bg-nx-panel text-sm text-nx-mute">{tx("Choisissez une conversation.")}</section>;

  return (
    <section className="flex min-h-0 flex-col rounded-xl border border-nx-line bg-nx-panel">
      <div className="flex-1 space-y-3 overflow-y-auto p-4" style={{ maxHeight: "65vh" }}>
        {conv.messages.map((m) => {
          const out = m.direction === "out";
          const draft = m.status === "draft";
          const cls = !out ? "bg-nx-panel2 border-nx-line" : draft ? "border-dashed border-nx-amber/70 bg-nx-amber/5"
            : m.status === "failed" ? "border-nx-hot/60 bg-nx-hot/10" : m.status === "rejected" ? "border-nx-line opacity-50"
            : m.author === "ai" ? "border-nx-cyan/40 bg-nx-cyan/10" : "border-nx-ok/40 bg-nx-ok/10";
          return (
            <div key={m.id} className={`flex ${out ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[75%] rounded-xl border px-3 py-2 text-sm ${cls}`}>
                <div className="mb-1 text-[10px] uppercase tracking-wide text-nx-mute">
                  {m.author === "customer" ? tx("Client") : m.author === "ai" ? tx("Assistant{0}", m.ai_meta?.engine === "demo" ? " (démo)" : "") : m.staff_name ?? tx("Équipe")}
                  {" · "}{time(m.created_at)}
                  {draft && <span className="text-nx-amber"> {tx("· brouillon")}</span>}
                  {m.status === "failed" && <span className="text-nx-hot"> {tx("· non envoyé")}</span>}
                  {m.status === "rejected" && <span> {tx("· rejeté")}</span>}
                </div>
                {editing?.id === m.id ? (
                  <textarea className={input} rows={4} value={editing.body} onChange={(e) => setEditing({ ...editing, body: e.target.value })} />
                ) : <div className="whitespace-pre-wrap">{m.body}</div>}
                {m.status === "failed" && m.ai_meta?.error && <div className="mt-1 text-xs text-nx-hot">{m.ai_meta.error}</div>}
                {m.ai_meta?.tools?.length > 0 && (
                  <div className="mt-1 text-[10px] text-nx-mute">{tx("outils :")} {m.ai_meta.tools.map((t: any) => t.tool).join(", ")}</div>
                )}
                {draft && (
                  <div className="mt-2 flex gap-2">
                    <button className={btnMain} onClick={() => onAct(async () => {
                      await apiFetch(`/api/v1/whatsapp/messages/${m.id}/approve`, { method: "POST", body: JSON.stringify({ body: editing?.id === m.id ? editing.body : m.body }) });
                      setEditing(null);
                    })}>{tx("Envoyer")}</button>
                    {editing?.id !== m.id && <button className={btn} onClick={() => setEditing({ id: m.id, body: m.body })}>{tx("Modifier")}</button>}
                    <button className={btn} onClick={() => onAct(() => apiFetch(`/api/v1/whatsapp/messages/${m.id}/reject`, { method: "POST" }))}>{tx("Rejeter")}</button>
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>
      <form className="flex gap-2 border-t border-nx-line p-3" onSubmit={(e) => {
        e.preventDefault(); const b = text.trim(); if (!b) return;
        onAct(async () => { await apiFetch(`/api/v1/whatsapp/conversations/${conv.id}/messages`, { method: "POST", body: JSON.stringify({ body: b }) }); setText(""); });
      }}>
        <input className={input} value={text} onChange={(e) => setText(e.target.value)} placeholder={tx("Répondre au client (l'équipe reprend la main)")} aria-label={tx("Réponse de l'équipe")} />
        <button className={btnMain} disabled={!text.trim()}>{tx("Envoyer")}</button>
      </form>
    </section>
  );
}

function RequestCard({ r, onDecide }: { r: Req; onDecide: (r: Req, approve: boolean, note?: string) => void }) {
  const [note, setNote] = useState("");
  return (
    <div className="space-y-2 rounded-xl border border-nx-line bg-nx-panel p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{KIND[r.kind]}</span>
        <span className={`text-xs ${r.status === "pending" ? "text-nx-amber" : r.status === "approved" ? "text-nx-ok" : "text-nx-mute"}`}>
          {r.status === "pending" ? tx("● en attente") : r.status === "approved" ? tx("✓ confirmée") : tx("refusée")}
        </span>
      </div>
      {r.contact && <div className="text-xs text-nx-mute">{r.contact} · {time(r.created_at)}</div>}
      {r.items.length > 0 && (
        <ul className="text-xs">
          {r.items.map((i, k) => <li key={k}>{i.name} {tx("×")} {i.quantity}{i.prescription_required && <span className="text-nx-amber"> {tx("· sur ordonnance")}</span>}</li>)}
        </ul>
      )}
      {r.needs_prescription && <p className="text-xs text-nx-amber">{tx("▲ Ordonnance à vérifier par un pharmacien avant toute remise.")}</p>}
      {r.note && <p className="text-xs text-nx-mute">« {r.note} »</p>}
      {r.status === "pending" ? (
        <>
          <input className={input} value={note} onChange={(e) => setNote(e.target.value)} placeholder={tx("Message au client (facultatif)")} />
          <div className="flex gap-2">
            <button className={btnMain} onClick={() => onDecide(r, true, note)}>{tx("Confirmer")}</button>
            <button className={btn} onClick={() => onDecide(r, false, note)}>{tx("Refuser")}</button>
          </div>
        </>
      ) : r.decision_note && <p className="text-xs text-nx-mute">{r.decision_note}</p>}
    </div>
  );
}

function RequestList({ reqs, onDecide, onOpen }: { reqs: Req[]; onDecide: (r: Req, approve: boolean, note?: string) => void; onOpen: (convId: string) => void }) {
  if (reqs.length === 0) return <p className="text-sm text-nx-mute">{tx("Aucune demande en attente.")}</p>;
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {reqs.map((r) => (
        <div key={r.id} className="space-y-1">
          <RequestCard r={r} onDecide={onDecide} />
          <button className="text-xs text-nx-mute hover:text-nx-cyan" onClick={() => onOpen(r.conversation_id)}>{tx("Voir la conversation →")}</button>
        </div>
      ))}
    </div>
  );
}

function Simulator({ onSent, onError }: { onSent: (convId: string) => void; onError: (m: string) => void }) {
  const [f, setF] = useState({ phone: "+509 3700 0001", name: tx("Cliente test"), text: tx("Bonjour, avez-vous du paracétamol ?") });
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-2 rounded-xl border border-dashed border-nx-line p-3 text-sm">
      <div className="text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Simulateur client")}</div>
      <div className="grid grid-cols-2 gap-2">
        <input className={input} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} aria-label={tx("Téléphone du client")} />
        <input className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} aria-label={tx("Nom du client")} />
      </div>
      <textarea className={input} rows={2} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} aria-label={tx("Message du client")} />
      <button className={btnMain} disabled={busy || !f.text.trim()} onClick={async () => {
        setBusy(true);
        try {
          const r = await apiFetch<{ conversation_id: string }>("/api/v1/whatsapp/simulate", { method: "POST", body: JSON.stringify({ ...f, phone: f.phone.replace(/\s/g, "") }) });
          setF({ ...f, text: "" }); onSent(r.conversation_id);
        } catch (e: any) { onError(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
      }}>{busy ? tx("L'assistant répond…") : tx("Envoyer comme client")}</button>
    </div>
  );
}

function SettingsModal({ st, onClose, onSaved }: { st: Status; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ ...st.channel, external_id: st.channel.external_id ?? "", display_phone: st.channel.display_phone ?? "", pharmacy_info: st.channel.pharmacy_info ?? "" });
  const [err, setErr] = useState<string | null>(null);
  const api = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={tx("Réglages WhatsApp")} className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-xl border border-nx-line bg-nx-panel p-5" onClick={(e) => e.stopPropagation()}>
        <h3 className="mb-3 text-lg font-semibold">{tx("Réglages WhatsApp")}</h3>
        {err && <p className="mb-3 text-sm text-nx-hot">{err}</p>}
        <div className="space-y-3 text-sm">
          <label className="block">{tx("Fournisseur")}
            <select className={input} value={f.provider} onChange={(e) => setF({ ...f, provider: e.target.value as Channel["provider"] })}>
              <option value="demo">{tx("Démonstration (simulateur)")}</option><option value="meta">{tx("Meta WhatsApp Cloud API")}</option><option value="twilio">{tx("Twilio (bientôt)")}</option>
            </select>
          </label>
          {f.provider === "meta" && (
            <>
              <div className="grid grid-cols-2 gap-3">
                <label className="block">{tx("Identifiant du numéro (phone_number_id)")}<input className={input} value={f.external_id} onChange={(e) => setF({ ...f, external_id: e.target.value })} /></label>
                <label className="block">{tx("Numéro affiché")}<input className={input} value={f.display_phone} onChange={(e) => setF({ ...f, display_phone: e.target.value })} placeholder="+509 …" /></label>
              </div>
              <div className="rounded border border-nx-line p-3 text-xs text-nx-mute">
                {tx("URL du webhook à déclarer chez Meta :")} <span className="text-nx-ink">{api}{st.webhook_path}</span><br />
                {tx("Secrets côté serveur (fichier .env) :")} {st.meta_ready ? <span className="text-nx-ok">{tx("✓ configurés")}</span> : <span className="text-nx-amber">{tx("▲ WHATSAPP_VERIFY_TOKEN, WHATSAPP_APP_SECRET et WHATSAPP_ACCESS_TOKEN à renseigner")}</span>}
              </div>
            </>
          )}
          <label className="block">{tx("Assistant")}
            <select className={input} value={f.ai_mode} onChange={(e) => setF({ ...f, ai_mode: e.target.value as Channel["ai_mode"] })}>
              <option value="auto">{tx("Répond automatiquement")}</option><option value="draft">{tx("Prépare des brouillons que l'équipe valide")}</option><option value="off">{tx("Coupé (l'équipe répond seule)")}</option>
            </select>
          </label>
          <label className="block">{tx("Informations données aux clients (adresse, horaires, livraison)")}
            <textarea className={input} rows={4} value={f.pharmacy_info} onChange={(e) => setF({ ...f, pharmacy_info: e.target.value })} placeholder={tx("Ex. Ouvert du lundi au samedi de 8 h à 20 h, rue …, Pétion-Ville. Livraison à Delmas et Pétion-Ville.")} />
          </label>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
          <button className={btnMain} onClick={async () => {
            try {
              await apiFetch("/api/v1/whatsapp/channel", { method: "PUT", body: JSON.stringify({ ...f, external_id: f.external_id || null, display_phone: f.display_phone || null, pharmacy_info: f.pharmacy_info || null }) });
              onSaved();
            } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
          }}>{tx("Enregistrer")}</button>
        </div>
      </div>
    </div>
  );
}
