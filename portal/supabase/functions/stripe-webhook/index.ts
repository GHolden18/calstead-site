// Stripe -> portal: keeps public.invoices in step with Stripe invoices.
// Secrets (set in Supabase, never in this repo): STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET.
// Deploy with JWT verification OFF: Stripe signs the request instead, and we check that signature.
import Stripe from "npm:stripe@23.2.0";
import { createClient } from "npm:@supabase/supabase-js@2.120.0";

const stripe = new Stripe(Deno.env.get("STRIPE_SECRET_KEY") ?? "");
const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});

const HANDLED = new Set([
  "invoice.finalized", "invoice.updated", "invoice.paid", "invoice.payment_failed",
  "invoice.voided", "invoice.marked_uncollectible",
]);

const day = (s?: number | null) => (s ? new Date(s * 1000).toISOString().slice(0, 10) : null);

function periodLabel(inv: Stripe.Invoice): string {
  const start = inv.lines?.data?.[0]?.period?.start ?? inv.period_start;
  return start ? new Date(start * 1000).toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }) : "";
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("POST only", { status: 405 });
  const sig = req.headers.get("stripe-signature");
  const body = await req.text();
  let event: Stripe.Event;
  try {
    event = await stripe.webhooks.constructEventAsync(body, sig ?? "", Deno.env.get("STRIPE_WEBHOOK_SECRET") ?? "");
  } catch (_e) {
    return new Response("bad signature", { status: 400 });
  }
  if (!HANDLED.has(event.type)) return new Response("ignored", { status: 200 });

  const inv = event.data.object as Stripe.Invoice;
  const customer = typeof inv.customer === "string" ? inv.customer : inv.customer?.id;
  const { data: client } = await db.from("clients").select("id").eq("stripe_customer_id", customer).maybeSingle();
  if (!client) return new Response("no client for this customer", { status: 200 });
  if (inv.status === "draft") return new Response("draft skipped", { status: 200 });

  const row = {
    client_id: client.id,
    stripe_invoice_id: inv.id,
    number: inv.number ?? inv.id,
    period: periodLabel(inv),
    description: inv.lines?.data?.[0]?.description ?? "Managed AI employees",
    amount_cents: inv.amount_due,
    status: inv.status ?? "open",
    due_date: day(inv.due_date),
    paid_at: inv.status === "paid" ? new Date(((inv.status_transitions?.paid_at) ?? Date.now() / 1000) * 1000).toISOString() : null,
    hosted_url: inv.hosted_invoice_url ?? null,
    pdf_url: inv.invoice_pdf ?? null,
  };
  const { error } = await db.from("invoices").upsert(row, { onConflict: "stripe_invoice_id" });
  if (error) return new Response("db error: " + error.message, { status: 500 });
  return new Response("ok", { status: 200 });
});
