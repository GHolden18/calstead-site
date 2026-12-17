// The portal's connection to its Supabase project. Both values are public by design
// (the publishable key only works through the database's row-level security rules).
// Left empty, the portal runs in demo mode with made-up data. /portal/?demo always shows the demo.
window.PORTAL_CONFIG = {
  supabaseUrl: "https://zlndifxflsisksppjnso.supabase.co",
  supabaseKey: "sb_publishable_PqvIlXqZ9EIsKUa4hvowkw_VJ8ZkRfC",
  functionsUrl: "" // optional; defaults to supabaseUrl + "/functions/v1"
};
