// Opens Stripe's customer portal so a client can change their card or bank account.
// Called from the portal with the signed-in user's token (JWT verification ON).
// Secret: STRIPE_SECRET_KEY. Optional: PORTAL_RETURN_URL (default https://calsteadstudios.com/portal/#billing), PORTAL_ORIGIN (default https://calsteadstudios.com).
import Stripe from "npm:stripe@23.2.0";
import { createClient } from "npm:@supabase/supabase-js@2.120.0";

const stripe = new Stripe(Deno.env.get("STRIPE_SECRET_KEY") ?? "");
const cors = {
  "Access-Control-Allow-Origin": Deno.env.get("PORTAL_ORIGIN") ?? "https://calsteadstudios.com",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (o: unknown, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { ...cors, "Content-Type": "application/json" } });

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: cors });
  const auth = req.headers.get("Authorization") ?? "";
  // A client acting as the signed-in user: RLS decides what they can see.
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_ANON_KEY")!, {
    global: { headers: { Authorization: auth } },
    auth: { persistSession: false },
  });
  if (req.method !== "POST") return json({ error: "POST only" }, 405);
  const { client_id } = await req.json().catch(() => ({}));
  if (!client_id) return json({ error: "client_id needed" }, 400);

  const { data: allowed } = await db.rpc("can_pay_for", { p_client: client_id });
  if (!allowed) return json({ error: "Only people who can pay for this account can change how it pays." }, 403);
  const { data: client } = await db.from("clients").select("stripe_customer_id").eq("id", client_id).maybeSingle();
  if (!client?.stripe_customer_id) return json({ error: "Billing isn't set up for this account yet." }, 409);

  try {
    const session = await stripe.billingPortal.sessions.create({
      customer: client.stripe_customer_id,
      return_url: Deno.env.get("PORTAL_RETURN_URL") ?? "https://calsteadstudios.com/portal/#billing",
    });
    return json({ url: session.url });
  } catch (e) {
    console.error("stripe billing portal:", e);
    return json({ error: "Billing is having trouble right now. Please try again, or email Gabe." }, 502);
  }
});
