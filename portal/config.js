// The portal's connection to its Supabase project. Both values are public by design
// (the publishable key only works through the database's row-level security rules).
// Left empty, the portal runs in demo mode with made-up data.
window.PORTAL_CONFIG = {
  supabaseUrl: "",
  supabaseKey: "",
  functionsUrl: "" // optional; defaults to supabaseUrl + "/functions/v1"
};
