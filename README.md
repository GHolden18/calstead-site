# calstead-site

The website for Calstead Studios LLC, served at https://calsteadstudios.com by GitHub Pages.

Plain HTML and CSS, no build step. `index.html` is the home page; `privacy/` is the one privacy
policy for the website, the business side and every app. Its app sections say the same as each
app's own policy (`src/data/legal.ts` in the Fatside repo and in the Knavery repo,
`GHolden18/tomfoolery`; `src/data/privacy.ts` in the Setdown repo, `GHolden18/glassdown`), so
change both together. The old `fatside/privacy/`, `knavery/privacy/`, `setdown/privacy/` and
`clinkless/privacy/` addresses redirect to their section; keep them, since app listings may point
there. `fatside/terms/` is Fatside's terms of use; `knavery/` and `setdown/` are those apps' pages
(`clinkless/` redirects to Setdown); `assets/site.css` is the one stylesheet. `CNAME` holds the domain. `portal/` is the client portal (see `portal/README.md`).
