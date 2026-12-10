const state = {
  currentSubId: null,
  currentSubCards: [],
  currentSubData: null,
  selectedCardIds: new Set(),
  bulkSelectMode: false,
  subSelectedLanguages: new Set(),
  allCardsSelectedLanguages: new Set(),
  subFilterMode: "all",
  subGradeFilter: "ALL",
  allCardsCache: [],
  allCardsGradeFilter: "ALL",
  moveTargetIds: [],
  currentCardId: null,
  currentCardData: null,
  wizardSubId: null,
  wizardSubCompany: "",
  wizardCardsAdded: 0,
  lightboxFlipped: false,
  activePasteSide: null,
  currentView: "view-home",
  scrollPositions: {},
  lastCardSnapshot: null,
  lightboxGroup: "raw",
  lightboxZoom: 1,
  lightboxPanX: 0,
  lightboxPanY: 0,
  isPanning: false,
  cardFormDirty: false,
  panMoved: false,
  panStartX: 0,
  panStartY: 0,
};

const $ = (id) => document.getElementById(id);

function getTheme() {
  return localStorage.getItem("tcg_theme") || "water";
}

const DEFAULT_BRAND_SVG = `
  <svg viewBox="0 0 36 36" width="24" height="24" aria-hidden="true">
    <circle cx="18" cy="18" r="15" fill="none" stroke="currentColor" stroke-width="2.4"/>
    <path d="M3 18h10a5 5 0 0 0 10 0h10" fill="none" stroke="currentColor" stroke-width="2.4"/>
    <circle cx="18" cy="18" r="3.2" fill="currentColor"/>
  </svg>
`;

function applyBrandUI(b) {
  if (!b) return;
  if ($("brand-title-text")) $("brand-title-text").textContent = b.brand_name || "TCG Grading Vault";
  if ($("brand-sub-text")) $("brand-sub-text").textContent = b.brand_subtitle || "100% Local Storage • TCG Slab & Profit Tracker";
  document.title = `${b.brand_name || "TCG Grading Vault"} — Local Vault`;
  const box = $("brand-badge-box");
  if (box) {
    if (b.brand_icon) {
      box.innerHTML = `<img src="${resolveImgSrc(b.brand_icon)}" alt="Vault Icon" />`;
    } else {
      box.innerHTML = DEFAULT_BRAND_SVG;
    }
  }
}

async function loadBrandSettings() {
  try {
    const b = await apiJson("/api/brand");
    applyBrandUI(b);
  } catch {
    // ignore
  }
}

function activateInlineRename(titleEl, currentTitle, onSave) {
  if (!titleEl || titleEl.querySelector("input")) return;
  const origText = currentTitle;
  const inp = document.createElement("input");
  inp.type = "text";
  inp.className = "inline-rename-input";
  inp.value = origText;
  titleEl.textContent = "";
  titleEl.appendChild(inp);
  inp.focus();
  inp.select();

  let finished = false;
  const finish = async (save) => {
    if (finished) return;
    finished = true;
    const nextVal = inp.value.trim();
    if (save && nextVal && nextVal !== origText) {
      titleEl.textContent = nextVal;
      await onSave(nextVal);
    } else {
      titleEl.textContent = origText;
    }
  };

  inp.addEventListener("click", (e) => e.stopPropagation());
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      finish(true);
    } else if (e.key === "Escape") {
      e.preventDefault();
      finish(false);
    }
  });
  inp.addEventListener("blur", () => finish(true));
}

function getSubBorderColors() {
  try {
    const saved = JSON.parse(localStorage.getItem("tcg_sub_border_colors") || "{}");
    return {
      completed: saved.completed || "#10b981",
      partial: saved.partial || "#f59e0b",
      inGrading: saved.inGrading || "#3b82f6",
      notShipped: saved.notShipped || "#a855f7",
      noCompleted: Boolean(saved.noCompleted),
      noPartial: Boolean(saved.noPartial),
      noInGrading: Boolean(saved.noInGrading),
      noNotShipped: Boolean(saved.noNotShipped),
    };
  } catch {
    return {
      completed: "#10b981", partial: "#f59e0b", inGrading: "#3b82f6", notShipped: "#a855f7",
      noCompleted: false, noPartial: false, noInGrading: false, noNotShipped: false,
    };
  }
}

function saveSubBorderColors(cfg) {
  localStorage.setItem("tcg_sub_border_colors", JSON.stringify(cfg));
}

function showMissingCompanyError() {
  const picker = $("company-picker");
  const msg = $("company-error-msg");
  if (picker) {
    picker.classList.add("needs-selection");
    picker.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  if (msg) msg.style.display = "block";
}

function clearMissingCompanyError() {
  const picker = $("company-picker");
  const msg = $("company-error-msg");
  if (picker) picker.classList.remove("needs-selection");
  if (msg) msg.style.display = "none";
}

const SVG_PENCIL = `<svg class="svg-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`;
const SVG_TRASH = `<svg class="svg-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>`;

const PAGE_HELP_CONTENT = {
  "view-home": [
    {
      title: "📊 Dashboard Stats, Not Shipped & Portfolio ROI",
      items: [
        "View Completed, In Grading, Not Shipped / Preload cards, Gem Rate (10s %), Collective Costs, Realized Profit, and dedicated Portfolio ROI.",
        "Use the subtle Recalculate Stats button below the cards to refresh totals anytime, and hover over any Collection Pipeline segment for exact counts.",
      ],
    },
    {
      title: "☰ Global List vs. ⊞ Cards & Custom Outlines",
      items: [
        "Toggle ☰ List / ⊞ Cards to switch the entire app between compact single-line rows (with full-width card thumbnails + hover zoom) and card grids.",
        "Use 🎨 Card Colors to customize outline colors for Completed, Partially Graded, In Grading, and Not Shipped—or toggle No outline per status.",
      ],
    },
    {
      title: "🔍 Global Search & 🗂️ All Cards",
      items: [
        "Search any card across all submissions from the Home search bar, or click 🗂️ All Cards to browse and sort the full database.",
      ],
    },
  ],
  "view-wizard": [
    {
      title: "⚡ Unified Submission Import (No Filename Rules)",
      items: [
        "Drop any PSA Order CSV (saves PSA Image Zip links), Fanatics CSV, GameStop/BGS copied text or printed PDF, Excel/Word cert list, or screenshot (OCR).",
        "Leave 'Pull slab scans now' unchecked for instant creation when your file already has card names and grades.",
      ],
    },
    {
      title: "🛒 Separate eBay Sales & Bookkeeping Import",
      items: [
        "Use the eBay card (no grader required) to upload eBay Paid & Shipped CSVs. Buyer PII is 100% stripped; preview matched graded cards before marking Sold and optionally create an eBay Sales sub for unmatched items.",
      ],
    },
    {
      title: "➕ Manual Entry, Quantity & Link-Only",
      items: [
        "Add cards with Quantity (1–200), or paste ONLY a graded card link / Cert # (no card name needed). Check Preload if not shipped yet.",
      ],
    },
  ],
  "view-submission": [
    {
      title: "✨ Pull Missing Scans & Info vs. 🔁 Overwrite All",
      items: [
        "✨ Pull Missing Scans & Info only fetches missing scans/details. 🔁 Overwrite All Cert Scans refreshes HQ scans for every card. 💲 Pull All Market Values updates PriceCharting values across the sub.",
        "All batch pulls show a compact floating progress card at the bottom right (no screen blur) with a Cancel button.",
      ],
    },
    {
      title: "☑️ Bulk Actions & 📤 Share This Sub",
      items: [
        "Toggle ☑️ Bulk Actions to Set Status (e.g. Not Submitted), Bulk Edit (set, fees, curated date), Duplicate, Move, or Delete selected cards.",
        "📤 Share This Sub generates a PNG infographic for this submission only (graded slabs only + ROI).",
      ],
    },
  ],
  "view-card": [
    {
      title: "🏅 Cert Pulls, PSA Zip & BGS Verification",
      items: [
        "Click Pull Cert Scans to fetch official scans (opens a centered browser window when BGS/PSA requires Cloudflare verification). If imported from PSA CSV, click 📦 PSA Images Zip ↗ to download PSA's full image zip.",
      ],
    },
    {
      title: "📈 PriceCharting / TCGplayer Links & Profit vs. Market",
      items: [
        "Click 💲 Pull Market Value or paste a PriceCharting/TCGplayer URL in Manual Pricing Link—the link stays saved with an Open Link ↗ button.",
        "Sold cards display Net Profit, ROI %, and Sold Price vs. Market Value.",
      ],
    },
  ],
  "features": [
    {
      title: "📦 Submissions & Unified Smart Import",
      items: [
        "Track PSA, CGC, Beckett (BGS), and TAG submissions from Not Shipped / Preload through In Grading, Partially Graded, Completed, and Sold.",
        "One-click import from PSA Order CSVs, PSA Submission Form PDFs (auto-deduplicating Copy #1 vs Copy #2 and splitting grading/shipping costs), Fanatics Collect CSVs, GameStop/BGS PDFs or text, Excel/Word cert lists, and screenshots (OCR).",
      ],
    },
    {
      title: "🖼️ High-Res Cert Scans, Raw Photos & Hover Zoom",
      items: [
        "Fast-pull PSA CloudFront order zips in parallel batches, or fetch official PSA, CGC, BGS, and TAG cert scans and metadata automatically.",
        "Upload, drag-and-drop, or paste raw front/back photos and slab scans, inspect them in the 3D flip/zoom Lightbox, and hover any thumbnail across Home, Submissions, and eBay Review for instant zoom.",
      ],
    },
    {
      title: "💲 Market Values, Portfolio ROI & Collectr Export",
      items: [
        "Pull PriceCharting graded values individually or across an entire submission, and track Realized Profit, Unrealized (Unsold/Hold) Profit, Total Card Values (graded value or acquisition cost), and Overall Portfolio ROI.",
        "Export any submission via 📋 Export for Collectr as a TCGplayer/Collectr-compatible CSV or plain-text .txt file.",
      ],
    },
    {
      title: "🧾 eBay Sales & Zero-PII Bookkeeping",
      items: [
        "Import eBay Paid & Shipped CSVs with buyer PII stripped automatically, strict grade/year/card # matching, multi-match submission pickers, profit previews, and a one-click Import Without Marking Sold option.",
        "Download a clean bookkeeping CSV and generate themed PNG stat infographics for your entire vault, a submission, or any individual card.",
      ],
    },
  ],
  "versions": [
    {
      title: "v0.94.2.04 — Sale Source Tracking, Pop Pill in Subs, Re-Pull Link, Notes Popout, Esc Close & ##/Image Fixes",
      items: [
        "Sale Source Tracking: Automatically tags Sale Source ('eBay' for eBay CSV imports, 'PSA Offer' / 'PSA Vault' for PSA Collection CSV imports) and adds an editable Sale Source field + tile badge on Sold cards.",
        "Submission Card Tile Cleanup: Removed the Curated Date pill from submission card tiles and ensured the Pop pill displays directly in its place.",
        "Card Number # / ## Fix: Cleaned up existing ## card numbers, stripped leading # when rendering card titles, and blocked # and special characters in Card # inputs (letters, numbers, /, - allowed).",
        "One-Click ↻ Re-Pull Link Button: Added a dedicated Re-Pull Link button right beside the Cert / Listing URL box to refresh Fanatics/cert data and population counts in one click.",
        "Fanatics Back-Image Duplicate Fix: Prevented Fanatics Collect scrapes from saving a duplicate front slab image into the Cert Back slot.",
        "Card Notes Popout & Esc to Close: Added a themed ⛶ expand button on Card Notes to view/edit in a large popup window, and enabled the Esc key to close any open popup/modal.",
      ],
    },
    {
      title: "v0.94.2.3 — eBay 3-Letter Card Match Fix, Sub-Scoped PSA Vault Import, Seamless Pop & Pristine 10 Fixes",
      items: [
        "eBay Sales Matching Fix: Lowered card-name token threshold from 4+ to 3+ characters (and 2+ fallback) so 3-letter Pokémon like 'Mew' (e.g. Mew Ex-Holo #88) match existing submission cards instead of creating duplicates.",
        "Sub-Scoped PSA Vault CSV Import: Importing a PSA Vault CSV inside a specific submission now matches strictly within that sub (with normalized Cert #s and Card # + Name + Grade fallback) instead of spinning up a duplicate new sub for unmatched rows.",
        "Seamless Pop Report & Card Tile Display: Removed the redundant 'Pop' word inside the Pop input field, made Pull Cert Scans automatically check the saved Fanatics link for Pop data, made 🔗 Attach Fanatics URLs always visible for batch-attaching links + Pop reports, and added Pop/URL support to Fanatics CSV import.",
        "Pristine 10 & Feedback Polish: Preserved 'Pristine 10' and 'Black Label 10' grades across Fanatics/cert scrapes (including 'CGC 10 Pristine' titles) and auto-closed the Feedback popup after clicking Add to Living Log.",
      ],
    },
    {
      title: "v0.94.2.2 — PSA Vault / Offers CSV Import, Trailing Cards Tracker, PSA/BGS Pop & CGC Pristine Fix",
      items: [
        "PSA Vault / Offers Collection CSV Import: Added 🏛️ PSA Vault CSV on Home and 🏛️ Import PSA Vault CSV inside Submissions. Matches Cert #s to existing submissions first (updating grades, estimates, sold prices, and fees) and automatically creates a new submission for any unmatched cards.",
        "Trailing Cards & Unsold Visibility: Added Not Sold counts to every Home submission card (with ✅ All Sold and ⏳ Trailing badges), Home filter options (Has Unsold / Almost Closed 1–5 Left), a Not Sold counter in Submission Detail, and a ⏳ Trailing (Not Sold) filter pill.",
        "PSA, BGS & Fanatics Pop Report Auto-Pull + Card Tiles: Pull Cert Scans now extracts Population Reports from PSA, BGS, and Fanatics links, updates the Pop field automatically, and displays a Pop pill on every card tile in Submission Detail.",
        "CGC Pristine 10 Share Card Fix: Single-card Share infographics now size the Grade badge dynamically and preserve the true Pristine 10 / Black Label 10 grade instead of truncating.",
      ],
    },
    {
      title: "v0.94.2.1 — Grading Results Upload, Fanatics Pop Report & Existing-Sub Photo Import",
      items: [
        "Import Grading Results in Any Submission: Added 📥 Import Grading Results inside Submission Detail so submissions started from a 'submission is complete' / mailed-in PDF can upload grading results CSVs/PDFs/lists to populate Cert #s, Grades, and Slab Scans.",
        "Fanatics Collect Population Report: Extracts Pop Report data from Fanatics Collect links, displays it next to Cert Number, supports 'pop x' search across all views (with search bar examples), and renders Pop data on single-card Share graphics.",
        "Existing-Sub Photo Import: Dropping front/back photos while adding cards to an existing submission now automatically inherits that submission's grader and adds the cards directly into it.",
      ],
    },
    {
      title: "v0.94.2.0 — 16-Item Tester Feedback Rollup (Lightbox, Slab Photo OCR, Deduplication, Bulk Export & UI Fixes)",
      items: [
        "Open Folder & Image Deduplication: Explorer now opens in the foreground with the image selected (/select,), uploaded/downloaded images are deduplicated by SHA-256 hash, and unreferenced files are pruned on delete.",
        "Smart Slab Photo Import & Duplicate Fix: Fixed single-photo duplicate queueing in 1-photo mode, added Raw vs Graded Slab detection/selector (routing slab photos to cert slots), and prevented front slab images from pairing as backs.",
        "Pull Missing Certs OCR: Scans uploaded slab front photos for Cert #s when no cert or link is entered yet.",
        "Lightbox Zoom & Pan Polish: Enlarged the viewing frame, clicking while zoomed resets to 1x (second click flips), and dragging past the image edge no longer closes the viewer.",
        "UI & Theme Polish: Viewport-aware info tooltips (never clipped), themed browser autofill & select dropdowns, raised floating Feedback button above About, and added 4 new Share Infographic themes.",
        "Submission Power Tools: Added Listed status filter pill, multi-cert paste search (comma/space separated), Export Selected in Bulk Actions, and auto-Sold status when entering a Sold Price.",
      ],
    },
    {
      title: "v0.94.0.5 — Google Form Auto-Submit & Streamlined Feedback Log",
      items: [
        "Automatic Google Form Submission: Tester feedback now automatically submits to your linked Google Form / Google Sheet in the background while also saving to the living chronological log.",
        "Streamlined Feedback UI: Removed Discord webhook settings, kept a single 1-click Download Log (.md) button, and updated the tester field to 'Your name / Discord handle (optional)'.",
      ],
    },
    {
      title: "v0.94.0.4 — Top Profitable Slab Fix, Highest-Value Share Cards & Tester Feedback Logger",
      items: [
        "Top Profitable Slab Fix: Fixed unsold slab profit calculation to use current Market Value first (instead of stale initial value) and added cache-busting on Recalculate Stats so card edits and higher-profit slabs rotate in immediately.",
        "Clear URL Input Label: Added an explicit '🔗 Cert / Listing URL:' label in front of the graded card URL field.",
        "Highest-Value Featured Share Cards: Share infographics (Home, Submission, and Selected Cards) now sort cards by highest value so top-valued slabs are always featured.",
        "Floating Tester Feedback & Pin Dropper: Added a floating 💬 Feedback button with auto page annotation, click-to-drop issue pin (capturing element & coordinates), living chronological log (.md/.json download + multi-file consolidation), and optional Discord webhook auto-send.",
      ],
    },
    {
      title: "v0.94.0.3 — File Drop Staging, Visual Front/Back Photo Queue & Dynamic Pokéball Physics",
      items: [
        "Unified File Drop Staging: Dropping a file into the Create Submission page now stages it instead of auto-creating immediately, letting you enter details and options before clicking Import & Auto-Detect.",
        "Visual Front/Back Photo Queue & Better Detection: Lowered back-card threshold & broadened lighting tolerance, added append-friendly photo queueing, and added live Card Preview cards with 1-click Swap (⇄), Split (✂️), and Remove (✕) before importing.",
        "Authentic Pokéball Sprites & Elastic Collisions: Refined Poké Ball, Great Ball, Ultra Ball, Master Ball, Premier Ball (reddish center band & circle), and Luxury Ball SVGs, powered by a 60fps 2D elastic collision physics engine with dynamic paths.",
      ],
    },
    {
      title: "v0.94.0.2 — Smart Front/Back Photo Pairing, Featured Photo Dropzone, Home Drop Staging & Fanatics CSV Fix",
      items: [
        "Smart Front/Back Photo Detection: Batch photo import now classifies each photo as Front or Back—auto-swapping reversed pairs and splitting unpaired Front-Only photos (e.g., 2 front photos) into separate cards.",
        "Featured Photo Dropzone: Moved Batch Photo Import above Unified File Import with a highlighted border, glow, and FEATURED badge.",
        "Home Drop Staging: Dropping a file onto the Home '+ New Submission' card now opens the Submission Creation page with the file staged so you can enter details & options before importing.",
        "Fanatics Collectr CSV Fix: Accurately imports Card Name, Set Name, Collector Number (as Card #), Language (mapping Chinese -> Chinese (Simplified)), Grading Company, Grade, and Cert Number without polluting Card Name or importing Purchase Price.",
      ],
    },
    {
      title: "v0.94.0.1 — Restore App Script & Core Modals",
      items: [
        "Restored the missing app.js script tag in index.html so past submissions, stats, and all interactive views load immediately on startup.",
        "Restored the Showcase, Toast, Welcome Update, Stop Batch Choice, and Verify Value modals that were accidentally clipped when removing the auction tracker.",
        "Cleaned up leftover #auctions hash routing in app.js.",
      ],
    },
    {
      title: "v0.94.0.0 — Unified Drag-and-Drop Import, Photo-Pair OCR, Pokéball Sprites & Market Pull Refinement",
      items: [
        "Removed the unused Auction Tracking monitor, modals, and backend endpoints.",
        "Added drag-and-drop support to the Home '+ New Submission' card and unified Submission + eBay CSV file imports into one auto-detecting drag-and-drop zone.",
        "Added sequential Front/Back & Front-Only batch photo import with live progress popup and automatic OCR card name/number scanning.",
        "Added an optional Default Card Language selector on submission creation so all imported/added cards inherit and lock that language.",
        "Refined PSA Submission Form PDF parsing (extracting Set Names & Languages) and fixed Pull All Market Values to count raw cards, run 8x concurrently, and score Master Ball / Poke Ball / set matches.",
        "Added Floating Pokéball Sprites toggle in Theme Settings and Card Background Opacity slider in Card Colors.",
      ],
    },
    {
      title: "v0.93.92.0 — Multi-Language Filter, Top-Right Bulk Select, Status Group & Delete Warning",
      items: [
        "Placed Select All, Deselect All, and Done on the top-right row of the Bulk Actions bar (under Exit Bulk Mode and above Delete Selected).",
        "Grouped the Status dropdown and Set Status button inside a shared outline so they clearly work together.",
        "Added a unique red-and-white hazard-striped confirmation modal for Delete Selected.",
        "Upgraded the Submission and All Cards language filters to multi-select checkbox dropdowns and removed the generic Chinese option in favor of Chinese (Traditional) and Chinese (Simplified).",
        "Added an ⓘ info tooltip next to the Fanatics / Listing bulk action button.",
      ],
    },
    {
      title: "v0.93.91.9 — Asian Pokémon TCG Languages & Bulk Deselect All",
      items: [
        "Added Indonesian, Thai, Chinese (Traditional), and Chinese (Simplified) across Card Detail, Bulk Edit, and Submission/All Cards language filters, plus Fanatics title parsing.",
        "Added a Deselect All button next to Select All in the Submission page Bulk Actions bar.",
      ],
    },
    {
      title: "v0.93.91.8 — Bulk Edit Language & Manual Language Lock",
      items: [
        "Added a Language dropdown to the Bulk Edit modal on the Submission page (POST /api/cards/bulk-edit) to update language across multiple selected cards in one action.",
        "Added a language_locked flag so manually set languages (via Card Detail inline edit, Bulk Edit, or card creation) are preserved and never overwritten when pulling market value or cert data.",
      ],
    },
    {
      title: "v0.93.91.7 — Fix Card Update 500 Freeze (Missing Language Parameter)",
      items: [
        "Fixed a 500 Internal Server Error (NameError: name 'language' is not defined) when saving card edits via PUT /api/cards/{id}, which caused the UI to freeze during card updates.",
        "Also wired the language field into new card creation (POST /api/submissions/{id}/cards) so language is saved immediately.",
      ],
    },
    {
      title: "v0.93.91.6 — TCGplayer Language Category & Selected-Cards Grade Breakdown Share",
      items: [
        "Card Language Category: Automatically detects and assigns the card's Language (e.g. English, Japanese, Chinese, Korean) when pulling from TCGplayer, with an inline Language selector on Card Detail and Language search/filter support across Home, Submissions, and All Cards.",
        "Selected Cards Share Graphic: Bulk-selecting cards and clicking Share Graphic now calculates and renders the Grade Breakdown percentages & Gem Rate strictly for the selected cards.",
      ],
    },
    {
      title: "v0.93.91.6 — Faster Market Search, Full-Height Value Box & Share Stats Update",
      items: [
        "Faster Market Value Search: Added HTTP connection pooling, a 5-minute in-memory search cache, parallelized TCGdex card detail lookups (tried before slow browser fallback), and concurrent execution of TCGplayer + eBay + PriceCharting pulls for graded cards.",
        "Homepage Share Stats Infographic: Added the Not Submitted card count alongside Completed / In Grading in the overall share stats PNG.",
        "Full-Height Hero Price Box: Stretched the large Raw/Graded Market Value box top-to-bottom on the right side of Verify Card Match with larger typography, and removed the redundant small Raw value pill under the card details.",
      ],
    },
    {
      title: "v0.93.91.6 — Live Search Progress, Hover Zoom on Options, Enter-to-Save & UI Polish",
      items: [
        "Verify Card Match now opens immediately with an animated searching status banner so there is no blank wait while querying TCGplayer.",
        "Added hover-zoom previews for all candidate thumbnails and the matched card image inside Verify Card Match, plus a large theme-matched price readout on the right side of the matched card banner.",
        "Pressing Enter in Re-Search now triggers a new search, and pressing Enter in any inline card edit field exits editing and saves changes immediately.",
        "Styled '+ Add Card to Sub' with a distinct emerald accent button so it stands out, and restored the top-right 🗑️ delete button on individual card tiles in Submission Detail.",
        "Upgraded Fanatics auction/Buy Now image URLs for sharper previews and tightened Sold/Ended detection so active Buy Now listings are not falsely marked Sold."
      ]
    },
    {
      title: "v0.93.91.3 — Multi-Card Search List, Cards-Only Search Links & Fanatics Premier Sync Fix",
      items: [
        "Removed duplicate backend route shadowing so TCGplayer Cards-only search, inline Re-Search (?q=), and the clickable multi-card options list all execute reliably.",
        "Added fast TCGplayer English Pokémon Cards-only JSON search + fixed headless Playwright fallback so searches like 'mega rayquaza ex' return up to 16 card options in the Verify Card Match list.",
        "Fixed Search TCGplayer and Search PriceCharting buttons to always open the filtered Cards-only TCGplayer URL and PriceCharting search-products URL instead of direct or /all/ URLs.",
        "Updated Fanatics Auctions default URL to /activity/selling/active/auction (alongside /buy-now and /premier) and added browser profile locking to prevent Playwright 500 errors on Premier Auctions."
      ]
    },
    {
      title: "v0.93.91.2 — TCGplayer Cards-Only Search & Full Card Options List",
      items: [
        "Switched card value searches to TCGplayer's English Pokémon Cards-only search URL (ProductTypeName=Cards) to strip out sealed boxes, packs, and accessories.",
        "Prioritized live TCGplayer Cards-only search first so queries like 'Mega Rayquaza EX' return all matching card versions in the clickable Verify Card Match list.",
        "Updated Search TCGplayer buttons in single and bulk verification popups to open the same filtered Cards-only search.",
      ],
    },
    {
      title: "v0.93.91.2 — Reliable Card Match Images, Auto Front Photo Pull & Inline Re-Search",
      items: [
        "Fixed broken card match thumbnails by pulling verified TCGplayer product/CDN images with automatic fallback.",
        "Automatically downloads and saves the matched card's front image when a card has no raw front photo uploaded yet.",
        "Expanded multi-version candidate extraction and added an inline Re-Search bar inside the Verify Card Match popup.",
      ],
    },
    {
      title: "v0.93.91.2 — Name + Number Search, Clickable Match Picker & Hi-Res Auction Hover Zoom",
      items: [
        "Removed Set Name from card value search queries so lookups search strictly by Card Name + Card #.",
        "Added a clickable Multiple Matches Found list inside the Verify Card Match popup whenever a search returns multiple cards.",
        "Enlarged mouse-over auction image previews and improved Fanatics image URL unwrapping/srcset selection for sharper high-res photos.",
      ],
    },
    {
      title: "v0.93.91.2 — Scanner Basic Filter, Buy Now No-Timer, Auction Hover Zoom & Fanatics Buttons",
      items: [
        "Filtered out 'Basic' / 'Basig' OCR misreads so card photo scanning skips rarity/stage labels and captures the actual Pokémon name.",
        "Re-enabled the What's New popup automatically on every new version install and scoped it to show only the latest release's changes.",
        "Removed timers from Buy Now listings so they no longer count down or flip to Ended, and added mouse-over image zoom to Auction cards.",
        "Replaced the single Fanatics Selling button with a Fanatics card offering Import Buy Now, Import Auctions, and Import Premier Auctions.",
        "Added info (ⓘ) tooltips across Auctions, Card Scanner, and Value Verification controls.",
      ],
    },
    {
      title: "v0.93.91.2 — Reliable Card OCR, PriceCharting Search & Fanatics Sync Fixes",
      items: [
        "Added pure-Python RapidOCR (rapidocr-onnxruntime) as primary card scanner with tighter top-name & bottom-number crops, plus WinRT/Tesseract fallbacks.",
        "Added Search PriceCharting buttons alongside Search TCGplayer in both single and bulk Verify Card Match modals.",
        "Updated Fanatics Selling sync to default to /activity/selling/active/buy-now, filter out analytics/SDK noise (Braze/Amplitude), unwrap high-res images, and prevent false 'Ended' statuses or SQLite database-locked errors during refresh.",
      ],
    },
    {
      title: "v0.93.91.2 — 3-Column Card Detail Redesign & Inline Identity Editing",
      items: [
        "Redesigned Individual Card Detail into a 3-column layout: large main photo + 4-thumbnail switcher on the left, condensed equal-size Cert & Grade list in the middle, and combined Valuation, Costs & Profit on the right.",
        "Added inline-editable Card Name, Set Name, Card #, and Year in the hero header, consolidated Pull/Link buttons above Column 3, and placed Manual Pricing Link above Notes.",
      ],
    },
    {
      title: "v0.93.2 — Stop Import Keep/Delete Race Fix & Instant Request Abort",
      items: [
        "Removed the legacy auto-delete cancel handler on Smart Import so clicking Stop Import no longer deletes the submission before the Keep vs. Delete prompt appears.",
        "Added AbortController support to batch cert pulls and Smart Import so stopping cancels in-flight requests immediately instead of waiting 15–20 seconds.",
      ],
    },
    {
      title: "v0.93.1 — Smart Import SQL Fix & Setup Wizard Registry Version Fix, Multi-Part Versions & Order # Search Fix",
      items: [
        "Added a top-right Infographic Grading Timer card in Submission Detail showing Business Days, Calendar Days, an info tooltip, and a dedicated Edit Dates modal (keeping date fields in New Submission creation).",
        "Fixed Home search by Order / Submission # (including comma-separated order numbers) and full multi-part version display (0.xx.xx.x) across the Setup Wizard, About modal, and Update Checker.",
      ],
    },
    {
      title: "v0.80 — Live Auction Monitor, Streamer Showcase, Multi-Card Share, In-App Tabs & Updates",
      items: [
        "Added Live Auction Monitor (🔨 Auctions) for eBay & Fanatics Collect with 60s auto-refresh, card size slider, split-screen listing viewer, HTML+photo report download, and 1-click Match & Mark Sold into your vault.",
        "Added Streamer Showcase mode & Bulk Actions Share Graphic for multi-card presentations, In-App Tabbed Browser Drawer for cert/price links, GitHub Check for Updates, Home/End + Back to Top navigation, and responsive auto-fit card columns.",
      ],
    },
    {
      title: "v0.70 — Portfolio Card Values, Collectr Export, Windows Setup Wizard & Submission Sharing",
      items: [
        "Added Total Card Values (graded value or acquisition cost), Realized/Unrealized Profit on Home, and Sold Price on card tiles.",
        "Added Collectr CSV/TXT export, Share infographic theme swatches, persistent Bulk Mode, mouse Forward navigation, and Portable Submission Bundle Import/Export (data/shared_submissions/).",
        "Built the 1-click Windows Setup Wizard (setup_windows.bat) with custom install folder, Desktop & Start Menu shortcuts, App Mode auto-shutdown, and Windows Uninstall Programs support.",
      ],
    },
    {
      title: "v0.60 — Dedicated eBay Review Modal, Strict Matching & Fast PSA Zip Pulls",
      items: [
        "Built the full-screen eBay Sales & Bookkeeping Review modal with card thumbnails, hover zoom, multi-match pickers, profit previews, and Import Without Marking Sold.",
        "Added strict numeric grade, 4-digit year, card number, and language matching, 12x parallel PSA CloudFront zip scan pulling, and multi-page PSA Submission Form PDF import.",
      ],
    },
    {
      title: "v0.50 — Unified Smart Import, Global List/Card View & Floating Progress",
      items: [
        "Added Unified Smart Import (Fanatics CSV, PSA CSV, GameStop/BGS PDF/text, OCR), Global List vs. Cards toggle, and floating bottom-right batch progress.",
      ],
    },
    {
      title: "v0.40 — Themes, Custom Card Outlines, Home Search & Bulk Actions",
      items: [
        "Added 8 Pokémon-inspired themes, custom submission outline colors, Home global card search, and Bulk Actions (edit, status, duplicate, move, delete).",
      ],
    },
    {
      title: "v0.10 – v0.30 — Core Local Vault, Cert Fetching, PriceCharting & Infographics",
      items: [
        "Initial local FastAPI + SQLite vault for PSA, CGC, Beckett, and TAG submissions with raw/cert photo slots, 3D Lightbox, PriceCharting valuation, and PNG stat infographics.",
      ],
    },
  ],
};

function renderHelpTab(tabId) {
  const active = PAGE_HELP_CONTENT[tabId] ? tabId : "view-home";
  document.querySelectorAll("#help-tabs .filter-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.helpTab === active);
  });
  const body = $("help-body");
  if (!body) return;
  const welcomeToggleHtml = active === "versions"
    ? `<label style="display:flex;align-items:center;gap:8px;padding:10px 12px;margin-bottom:12px;border-radius:8px;background:var(--surface-2);border:1px solid var(--border);cursor:pointer;font-size:13px;">
        <input type="checkbox" id="howto-show-welcome-cb" ${localStorage.getItem("tcg_vault_welcome_disabled_ver") !== CURRENT_APP_VERSION ? "checked" : ""} />
        <span>Show "What's New" welcome popup on app startup</span>
      </label>`
    : "";
  body.innerHTML = welcomeToggleHtml + PAGE_HELP_CONTENT[active]
    .map(
      (sec) => `
      <div class="help-card">
        <h4>${escapeHtml(sec.title)}</h4>
        <ul>${sec.items.map((it) => `<li>${escapeHtml(it)}</li>`).join("")}</ul>
      </div>
    `
    )
    .join("");
  const wCb = $("howto-show-welcome-cb");
  if (wCb) {
    wCb.addEventListener("change", () => {
      if (wCb.checked) localStorage.removeItem("tcg_vault_welcome_disabled_ver");
      else localStorage.setItem("tcg_vault_welcome_disabled_ver", CURRENT_APP_VERSION);
      showToast(wCb.checked ? "Welcome popup enabled for future updates." : "Welcome popup disabled.");
    });
  }
}

function applyTheme(themeName) {
  const valid = [
    "light", "dark", "fire", "water", "fighting", "psychic", "grass", "lightning",
    "technology", "christmas", "newyears", "july4", "thanksgiving", "halloween",
  ];
  const chosen = valid.includes(themeName) ? themeName : "water";
  document.documentElement.setAttribute("data-theme", chosen);
  localStorage.setItem("tcg_theme", chosen);
  document.querySelectorAll(".theme-option").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themeChoice === chosen);
  });
}

function applyCardOpacity(pct) {
  const num = Math.max(35, Math.min(100, Number(pct) || 100));
  document.documentElement.style.setProperty("--card-opacity", (num / 100).toFixed(2));
  localStorage.setItem("tcg_card_opacity", String(num));
  if ($("card-opacity-slider")) $("card-opacity-slider").value = String(num);
  if ($("card-opacity-val")) $("card-opacity-val").textContent = `${num}%`;
}

let _pokeballAnimRaf = null;

function _pokeballSvgMarkup(variantIdx) {
  const kind = variantIdx % 6; // 0: Pokeball, 1: Great, 2: Ultra, 3: Master, 4: Premier, 5: Luxury
  const id = `pb_${variantIdx}_${Math.floor(Math.random() * 100000)}`;
  let topCol = "#dc2626";
  let botCol = "#f8fafc";
  let bandCol = "#0f172a";
  let ringStroke = "#0f172a";
  let btnFill = "#f8fafc";
  let centerDot = "#e2e8f0";
  let extra = "";

  if (kind === 1) {
    // Great Ball: blue top, two angled red fins
    topCol = "#2563eb";
    extra = '<path d="M8 15 L22 7 L25 13 L11 21 Z" fill="#dc2626"/><path d="M56 15 L42 7 L39 13 L53 21 Z" fill="#dc2626"/>';
  } else if (kind === 2) {
    // Ultra Ball: dark charcoal top, bold yellow H-arc
    topCol = "#1f2937";
    extra = '<path d="M15 4 h7 v14 h20 v-14 h7 v21 h-7 v-3 h-20 v3 h-7 z" fill="#facc15"/>';
  } else if (kind === 3) {
    // Master Ball: purple top, two pink bumps + white "M"
    topCol = "#7e22ce";
    extra = '<circle cx="17" cy="14" r="6" fill="#ec4899"/><circle cx="47" cy="14" r="6" fill="#ec4899"/><path d="M24 22 L24 12 L32 19 L40 12 L40 22" fill="none" stroke="#f8fafc" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>';
  } else if (kind === 4) {
    // Premier Ball: all white with reddish middle band & reddish center ring
    topCol = "#f8fafc";
    botCol = "#f8fafc";
    bandCol = "#ef4444";
    ringStroke = "#ef4444";
    centerDot = "#ef4444";
  } else if (kind === 5) {
    // Luxury Ball: matte black top & bottom, gold band + crimson inner ring
    topCol = "#18181b";
    botCol = "#18181b";
    bandCol = "#f59e0b";
    ringStroke = "#f59e0b";
    btnFill = "#fef3c7";
    centerDot = "#dc2626";
    extra = '<path d="M18 11 Q32 5 46 11" fill="none" stroke="#f59e0b" stroke-width="2.5" stroke-linecap="round"/>';
  }

  return `
    <svg viewBox="0 0 64 64" width="100%" height="100%" aria-hidden="true">
      <defs>
        <clipPath id="${id}_clip"><circle cx="32" cy="32" r="28"/></clipPath>
      </defs>
      <g clip-path="url(#${id}_clip)">
        <rect x="0" y="0" width="64" height="32" fill="${topCol}"/>
        <rect x="0" y="32" width="64" height="32" fill="${botCol}"/>
        ${extra}
        <ellipse cx="22" cy="15" rx="7" ry="3.5" transform="rotate(-25 22 15)" fill="#ffffff" opacity="0.24"/>
      </g>
      <circle cx="32" cy="32" r="28" fill="none" stroke="#0f172a" stroke-width="3.8"/>
      <line x1="4" y1="32" x2="60" y2="32" stroke="${bandCol}" stroke-width="5.2"/>
      ${kind === 4 ? '<line x1="4" y1="29.4" x2="60" y2="29.4" stroke="#0f172a" stroke-width="1"/><line x1="4" y1="34.6" x2="60" y2="34.6" stroke="#0f172a" stroke-width="1"/>' : ''}
      <circle cx="32" cy="32" r="9.5" fill="${btnFill}" stroke="${ringStroke}" stroke-width="3.8"/>
      <circle cx="32" cy="32" r="3.8" fill="${centerDot}"/>
    </svg>`;
}

function applyPokeballSprites(enabled) {
  const on = Boolean(enabled);
  localStorage.setItem("tcg_pokeball_sprites", on ? "true" : "false");
  if ($("toggle-pokeball-sprites")) $("toggle-pokeball-sprites").checked = on;
  if (_pokeballAnimRaf) {
    cancelAnimationFrame(_pokeballAnimRaf);
    _pokeballAnimRaf = null;
  }
  const layer = $("pokeball-bg-layer");
  if (!layer) return;
  layer.innerHTML = "";
  if (!on) return;

  const W = Math.max(320, window.innerWidth || 1200);
  const H = Math.max(320, window.innerHeight || 800);
  const count = 15;
  const balls = [];

  for (let i = 0; i < count; i++) {
    const size = 36 + ((i * 11) % 30);
    const r = size / 2;
    const x = r + Math.random() * Math.max(40, W - size * 2);
    const y = r + Math.random() * Math.max(40, H - size * 2);
    const speed = 0.55 + Math.random() * 0.85;
    const theta = Math.random() * Math.PI * 2;
    const el = document.createElement("div");
    el.className = "pokeball-sprite";
    el.style.width = `${size}px`;
    el.style.height = `${size}px`;
    el.innerHTML = _pokeballSvgMarkup(i);
    layer.appendChild(el);
    balls.push({
      el,
      x,
      y,
      r,
      mass: r * r,
      vx: Math.cos(theta) * speed,
      vy: Math.sin(theta) * speed,
      angle: Math.random() * 360,
      angVel: (Math.random() - 0.5) * 0.9,
    });
  }

  let lastTs = performance.now();
  const step = (ts) => {
    const dt = Math.min(2.5, Math.max(0.4, (ts - lastTs) / 16.67));
    lastTs = ts;
    const vw = window.innerWidth || 1200;
    const vh = window.innerHeight || 800;

    for (let i = 0; i < balls.length; i++) {
      const b = balls[i];
      // Subtle organic drift so paths evolve naturally over time
      b.vx += (Math.random() - 0.5) * 0.015 * dt;
      b.vy += (Math.random() - 0.5) * 0.015 * dt;
      const spd = Math.hypot(b.vx, b.vy);
      if (spd > 1.8) { b.vx = (b.vx / spd) * 1.8; b.vy = (b.vy / spd) * 1.8; }
      else if (spd < 0.35) { b.vx *= 1.05; b.vy *= 1.05; }

      b.x += b.vx * dt;
      b.y += b.vy * dt;
      b.angle = (b.angle + b.angVel * dt) % 360;

      if (b.x - b.r < 0) { b.x = b.r; b.vx = Math.abs(b.vx); b.angVel = (Math.random() - 0.5) * 1.1; }
      else if (b.x + b.r > vw) { b.x = vw - b.r; b.vx = -Math.abs(b.vx); b.angVel = (Math.random() - 0.5) * 1.1; }

      if (b.y - b.r < 0) { b.y = b.r; b.vy = Math.abs(b.vy); b.angVel = (Math.random() - 0.5) * 1.1; }
      else if (b.y + b.r > vh) { b.y = vh - b.r; b.vy = -Math.abs(b.vy); b.angVel = (Math.random() - 0.5) * 1.1; }
    }

    // Ball-to-ball elastic collisions
    for (let i = 0; i < balls.length; i++) {
      for (let j = i + 1; j < balls.length; j++) {
        const a = balls[i];
        const b = balls[j];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.hypot(dx, dy);
        const minDist = a.r + b.r;
        if (dist > 0 && dist < minDist) {
          const nx = dx / dist;
          const ny = dy / dist;
          const overlap = minDist - dist;
          const totalMass = a.mass + b.mass;
          a.x -= nx * overlap * (b.mass / totalMass);
          a.y -= ny * overlap * (b.mass / totalMass);
          b.x += nx * overlap * (a.mass / totalMass);
          b.y += ny * overlap * (a.mass / totalMass);

          const rvx = b.vx - a.vx;
          const rvy = b.vy - a.vy;
          const velAlongNormal = rvx * nx + rvy * ny;
          if (velAlongNormal < 0) {
            const jImp = (-1.95 * velAlongNormal) / (1 / a.mass + 1 / b.mass);
            const ix = jImp * nx;
            const iy = jImp * ny;
            a.vx -= ix / a.mass;
            a.vy -= iy / a.mass;
            b.vx += ix / b.mass;
            b.vy += iy / b.mass;
            a.angVel = Math.max(-1.6, Math.min(1.6, a.angVel + (Math.random() - 0.5) * 0.6));
            b.angVel = Math.max(-1.6, Math.min(1.6, b.angVel + (Math.random() - 0.5) * 0.6));
          }
        }
      }
    }

    for (const b of balls) {
      b.el.style.transform = `translate3d(${(b.x - b.r).toFixed(1)}px, ${(b.y - b.r).toFixed(1)}px, 0) rotate(${b.angle.toFixed(1)}deg)`;
    }
    _pokeballAnimRaf = requestAnimationFrame(step);
  };
  _pokeballAnimRaf = requestAnimationFrame(step);
}



function _isoDateLocal(dt) {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function getUsFederalHolidays(year) {
  const set = new Set();
  const addObserved = (m, d) => {
    const dt = new Date(year, m - 1, d);
    const dow = dt.getDay();
    if (dow === 6) dt.setDate(dt.getDate() - 1); // Sat -> Fri
    else if (dow === 0) dt.setDate(dt.getDate() + 1); // Sun -> Mon
    set.add(_isoDateLocal(dt));
  };
  const nthWeekday = (m, weekday, n) => {
    const first = new Date(year, m - 1, 1);
    const offset = (weekday - first.getDay() + 7) % 7;
    return _isoDateLocal(new Date(year, m - 1, 1 + offset + (n - 1) * 7));
  };
  const lastWeekday = (m, weekday) => {
    const last = new Date(year, m, 0);
    const offset = (last.getDay() - weekday + 7) % 7;
    return _isoDateLocal(new Date(year, m, -offset));
  };
  addObserved(1, 1);   // New Year's Day
  set.add(nthWeekday(1, 1, 3));  // MLK Jr. Day
  set.add(nthWeekday(2, 1, 3));  // Presidents' Day
  set.add(lastWeekday(5, 1));    // Memorial Day
  addObserved(6, 19);  // Juneteenth
  addObserved(7, 4);   // Independence Day
  set.add(nthWeekday(9, 1, 1));  // Labor Day
  set.add(nthWeekday(10, 1, 2)); // Columbus Day
  addObserved(11, 11); // Veterans Day
  set.add(nthWeekday(11, 4, 4)); // Thanksgiving
  addObserved(12, 25); // Christmas Day
  return set;
}

function calcGradingDays(startDateStr, endDateStr = "") {
  if (!startDateStr || !/^\d{4}-\d{2}-\d{2}$/.test(startDateStr.trim())) return null;
  const [y, m, d] = startDateStr.trim().split("-").map(Number);
  const start = new Date(y, m - 1, d);
  let end;
  let stopped = false;
  if (endDateStr && /^\d{4}-\d{2}-\d{2}$/.test(endDateStr.trim())) {
    const [ey, em, ed] = endDateStr.trim().split("-").map(Number);
    end = new Date(ey, em - 1, ed);
    stopped = true;
  } else {
    const now = new Date();
    end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }
  if (isNaN(start.getTime()) || isNaN(end.getTime()) || start > end) return { biz: 0, cal: 0, stopped };
  const holidayCache = new Map();
  const isHoliday = (dt) => {
    const yr = dt.getFullYear();
    if (!holidayCache.has(yr)) {
      const merged = new Set([...getUsFederalHolidays(yr), ...getUsFederalHolidays(yr + 1)]);
      holidayCache.set(yr, merged);
    }
    return holidayCache.get(yr).has(_isoDateLocal(dt));
  };
  const cal = Math.round((end - start) / 86400000);
  let biz = 0;
  const cur = new Date(start);
  cur.setDate(cur.getDate() + 1);
  while (cur <= end) {
    const dow = cur.getDay();
    if (dow !== 0 && dow !== 6 && !isHoliday(cur)) biz++;
    cur.setDate(cur.getDate() + 1);
  }
  return { biz, cal, stopped };
}

function fmtMoney(val) {
  const num = Number(val || 0);
  const sign = num < 0 ? "-" : "";
  return `${sign}$${Math.abs(num).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function resolveImgSrc(path) {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `/uploads/${path}`;
}

function detectLinkLabel(url) {
  if (!url) return "Open Link ↗";
  const low = url.toLowerCase();
  if (low.includes("fanaticscollect") || low.includes("pwcc")) return "Fanatics Collect ↗";
  if (low.includes("ebay.")) return "eBay ↗";
  if (low.includes("goldin.")) return "Goldin ↗";
  if (low.includes("ha.com")) return "Heritage ↗";
  if (low.includes("psacard.")) return "PSA Cert ↗";
  if (low.includes("cgccards.") || low.includes("cgcgrading.")) return "CGC Cert ↗";
  if (low.includes("beckett.")) return "Beckett ↗";
  if (low.includes("taggrading.")) return "TAG Cert ↗";
  if (low.includes("tcgplayer.")) return "TCGplayer ↗";
  if (low.includes("alt.xyz")) return "ALT ↗";
  try {
    const host = new URL(url).hostname.replace(/^www\./, "");
    return `${host} ↗`;
  } catch {
    return "Open Link ↗";
  }
}

function showToast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 3400);
}

function switchView(viewId, historyPayload = null, pushHistory = true, scrollMode = "top") {
  if (state.currentView && state.currentView !== viewId) {
    state.scrollPositions[state.currentView] = window.scrollY || 0;
  }
  state.currentView = viewId;
  if ($("thumb-hover-preview")) $("thumb-hover-preview").style.display = "none";
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  $(viewId).classList.add("active");
  $("btn-home-nav").style.display = viewId === "view-home" ? "none" : "inline-flex";
  if ($("btn-share-overall")) $("btn-share-overall").style.display = viewId === "view-home" ? "inline-flex" : "none";
  if ($("tip-share-overall")) $("tip-share-overall").style.display = viewId === "view-home" ? "inline-flex" : "none";
  if (pushHistory && historyPayload) {
    history.pushState(historyPayload, "", historyPayload.hash || "");
  }
  if (scrollMode === "preserve") {
    const curY = state._preserveScrollY ?? window.scrollY ?? 0;
    requestAnimationFrame(() => window.scrollTo(0, curY));
    return;
  }
  if (scrollMode === "restore") {
    const savedY = state.scrollPositions[viewId] || 0;
    requestAnimationFrame(() => window.scrollTo(0, savedY));
    return;
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function setCostInputValue(el, val) {
  if (val === null || val === undefined || val === "" || Number(val) === 0) {
    el.value = "";
  } else {
    el.value = val;
  }
}

function renderTopSlabShowcase(top) {
  const showcaseEl = $("top-slab-showcase");
  const gradePill = $("showcase-grade-pill");
  const body = $("showcase-body");

  if (!top) {
    gradePill.style.display = "none";
    showcaseEl.onclick = null;
    body.innerHTML = `<div class="showcase-empty muted">Mark a graded card as Sold to feature your highest-profit slab here.</div>`;
    return;
  }

  if (top.actual_grade) {
    gradePill.textContent = `${top.submission_company} ${top.actual_grade}`;
    gradePill.style.display = "inline-block";
  } else {
    gradePill.textContent = top.submission_company;
    gradePill.style.display = "inline-block";
  }

  const thumbHtml = top.image
    ? `<img class="showcase-thumb" src="${resolveImgSrc(top.image)}" alt="${escapeHtml(top.card_name)}" />`
    : `<div class="showcase-thumb-placeholder"><strong>${escapeHtml(top.submission_company)} ${escapeHtml(top.actual_grade || "")}</strong><span>Click to open &amp; pull scan</span></div>`;

  body.innerHTML = `
    ${thumbHtml}
    <div class="showcase-info" style="display:flex;flex-direction:column;justify-content:space-between;gap:8px;min-height:210px;padding:6px 0;flex:1;">
      <div>
        <div class="showcase-title" style="font-size:21px;line-height:1.2;">${escapeHtml(top.card_name)}</div>
        <div class="showcase-sub" style="font-size:13px;margin-top:4px;">${escapeHtml(top.submission_title)}${top.cert_number ? ` • Cert #${escapeHtml(top.cert_number)}` : ""}</div>
      </div>
      <div style="background:rgba(16,185,129,0.12);border:1px solid rgba(16,185,129,0.45);border-radius:10px;padding:10px 14px;">
        <div style="font-size:10.5px;font-weight:800;letter-spacing:0.5px;color:var(--muted);">${top.is_sold ? "REALIZED PROFIT" : "ESTIMATED PROFIT"}</div>
        <div class="showcase-profit" style="font-size:30px;">+${fmtMoney(top.profit)}</div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:12px;">
        <span class="pill">${top.is_sold ? "Sold" : "Graded Val"}: <strong>${fmtMoney(top.sold_price)}</strong></span>
        <span class="pill">Cost: <strong>${fmtMoney(top.total_cost)}</strong></span>
        <span class="pill pill-gem">ROI: <strong>+${top.roi_pct}%</strong></span>
      </div>
    </div>
  `;
  showcaseEl.onclick = () => openCardDetail(top.id);
}

/* ---------------- SHARE STATS INFOGRAPHIC ---------------- */
async function setInfographicTheme(themeName) {
  const th = themeName || getTheme();
  state._shareTheme = th;
  document.querySelectorAll("[data-share-theme]").forEach((b) => {
    b.classList.toggle("active", b.dataset.shareTheme === th);
  });
  if (state._shareCardIds && state._shareCardIds.length) {
    try {
      const resp = await fetch("/api/infographic/cards", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ card_ids: state._shareCardIds, theme: th, title: state._shareMultiTitle || "Selected Cards Showcase" }),
      });
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      $("share-preview-img").src = objUrl;
      $("btn-download-infographic").href = objUrl;
    } catch (_) {}
    return;
  }
  if (!state._shareBaseUrl) return;
  const sep = state._shareBaseUrl.includes("?") ? "&" : "?";
  const fullUrl = `${state._shareBaseUrl}${sep}theme=${encodeURIComponent(th)}&t=${Date.now()}`;
  $("share-preview-img").src = fullUrl;
  $("btn-download-infographic").href = fullUrl;
}

function openInfographicModal(url, title, filename, cardIds = null) {
  state._shareBaseUrl = url;
  state._shareCardIds = cardIds;
  state._shareMultiTitle = title;
  $("share-modal-title").textContent = title;
  $("btn-download-infographic").download = filename;
  setInfographicTheme(getTheme());
  $("share-modal").style.display = "flex";
}



/* ---------------- v0.80: IN-APP TABS, SHOWCASE, UPDATES, AUCTIONS & SCROLL ---------------- */
const inAppTabs = [];
let activeInAppTabIdx = -1;

function renderInAppTabs() {
  const drawer = $("inapp-tab-drawer");
  const listEl = $("inapp-tabs-list");
  const iframe = $("inapp-tab-iframe");
  const popout = $("inapp-popout-link");
  if (!drawer || !listEl || !iframe) return;
  if (!inAppTabs.length) {
    drawer.style.display = "none";
    iframe.src = "about:blank";
    return;
  }
  drawer.style.display = "flex";
  if (activeInAppTabIdx < 0 || activeInAppTabIdx >= inAppTabs.length) {
    activeInAppTabIdx = inAppTabs.length - 1;
  }
  const cur = inAppTabs[activeInAppTabIdx];
  listEl.innerHTML = inAppTabs.map((t, idx) => `
    <span class="inapp-tab-pill ${idx === activeInAppTabIdx ? "active" : ""}" data-tab-idx="${idx}">
      <span>${escapeHtml(t.label)}</span>
      <button type="button" data-close-tab="${idx}" style="background:none;border:none;color:inherit;cursor:pointer;padding:0;font-size:11px;">✕</button>
    </span>
  `).join("");
  listEl.querySelectorAll("[data-tab-idx]").forEach((el) => {
    el.addEventListener("click", (ev) => {
      if (ev.target.dataset.closeTab !== undefined) return;
      activeInAppTabIdx = Number(el.dataset.tabIdx);
      renderInAppTabs();
    });
  });
  listEl.querySelectorAll("[data-close-tab]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const idx = Number(btn.dataset.closeTab);
      inAppTabs.splice(idx, 1);
      if (activeInAppTabIdx >= inAppTabs.length) activeInAppTabIdx = inAppTabs.length - 1;
      renderInAppTabs();
    });
  });
  iframe.src = `/api/proxy-preview?inline_nav=1&url=${encodeURIComponent(cur.url)}`;
  if (popout) popout.href = cur.url;
}

function openInAppTab(url, label = "External View") {
  if (!url || !url.startsWith("http")) return;
  const existingIdx = inAppTabs.findIndex((t) => t.url === url);
  if (existingIdx >= 0) {
    activeInAppTabIdx = existingIdx;
  } else {
    inAppTabs.push({ url, label: label.slice(0, 26) });
    activeInAppTabIdx = inAppTabs.length - 1;
  }
  renderInAppTabs();
}

let showcaseCards = [];
let showcaseIdx = 0;
let showcaseBack = false;
let showcaseGridMode = false;

function renderStreamerShowcase() {
  const stage = $("showcase-stage");
  const counter = $("showcase-counter");
  const navBar = $("showcase-nav-bar");
  const modeBtn = $("btn-showcase-mode-toggle");
  if (!stage || !showcaseCards.length) return;
  if (modeBtn) modeBtn.textContent = showcaseGridMode ? "🎯 Spotlight View" : "⊞ Grid View";
  if (navBar) navBar.style.display = showcaseGridMode ? "none" : "flex";

  if (showcaseGridMode) {
    stage.innerHTML = `<div class="showcase-grid">${showcaseCards.map((c, idx) => {
      const img = showcaseBack ? (c.cert_back_image || c.raw_back_image || c.cert_front_image || c.raw_front_image) : (c.cert_front_image || c.raw_front_image || c.cert_back_image);
      const val = c.status === "Sold" && c.sold_price != null ? c.sold_price : c.market_value;
      return `<div class="panel" style="padding:12px;cursor:pointer;" data-spot-idx="${idx}">
        ${img ? `<img src="${resolveImgSrc(img)}" style="width:100%;height:210px;object-fit:contain;" />` : `<div class="muted" style="height:210px;display:flex;align-items:center;justify-content:center;">No Scan</div>`}
        <div style="font-weight:800;font-size:14px;margin-top:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(c.card_name)}</div>
        <div class="muted" style="font-size:12px;">${escapeHtml(c.actual_grade ? "Grade " + c.actual_grade : c.status)} ${c.cert_number ? "• #" + escapeHtml(c.cert_number) : ""}</div>
        <div style="font-size:15px;font-weight:800;color:var(--green,#10b981);margin-top:4px;">${val != null ? fmtMoney(val) : "Cost " + fmtMoney(c.total_cost)}</div>
      </div>`;
    }).join("")}</div>`;
    stage.querySelectorAll("[data-spot-idx]").forEach((el) => {
      el.addEventListener("click", () => {
        showcaseIdx = Number(el.dataset.spotIdx);
        showcaseGridMode = false;
        renderStreamerShowcase();
      });
    });
    return;
  }

  const c = showcaseCards[showcaseIdx];
  if (counter) counter.textContent = `${showcaseIdx + 1} / ${showcaseCards.length}`;
  const img = showcaseBack
    ? (c.cert_back_image || c.raw_back_image || c.cert_front_image || c.raw_front_image)
    : (c.cert_front_image || c.raw_front_image || c.cert_back_image);
  const val = c.status === "Sold" && c.sold_price != null ? c.sold_price : c.market_value;
  const prof = c.profit != null ? c.profit : c.est_profit;
  stage.innerHTML = `
    <div class="showcase-spotlight">
      <div style="text-align:center;">
        ${img ? `<img src="${resolveImgSrc(img)}" alt="${escapeHtml(c.card_name)}" />` : `<div class="muted" style="height:360px;display:flex;align-items:center;justify-content:center;border:1px dashed var(--border);border-radius:12px;">No Scan</div>`}
      </div>
      <div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
          ${c.submission_company ? `<span class="badge badge-${escapeHtml(c.submission_company)}">${escapeHtml(c.submission_company)}</span>` : ""}
          ${c.actual_grade ? `<span class="pill pill-gem" style="font-size:14px;">Grade ${escapeHtml(c.actual_grade)}</span>` : ""}
          ${c.cert_number ? `<span class="pill">Cert #${escapeHtml(c.cert_number)}</span>` : ""}
          <span class="pill">${escapeHtml(c.status)}</span>
        </div>
        <h2 style="font-size:28px;margin:0 0 6px;">${escapeHtml(c.card_name)}</h2>
        <div class="muted" style="font-size:15px;margin-bottom:18px;">${escapeHtml([c.card_year, c.set_name, c.card_number ? "#" + c.card_number : ""].filter(Boolean).join(" • "))}</div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;">
          <div class="stat-card"><div class="stat-label">Total Cost</div><div class="stat-value">${fmtMoney(c.total_cost)}</div></div>
          <div class="stat-card stat-blue"><div class="stat-label">${c.status === "Sold" ? "Sold Price" : "Market Value"}</div><div class="stat-value accent-blue">${val != null ? fmtMoney(val) : "—"}</div></div>
          <div class="stat-card stat-profit"><div class="stat-label">${c.status === "Sold" ? "Realized Profit" : "Est. Profit"}</div><div class="stat-value ${prof != null && prof < 0 ? "profit-neg" : "profit-pos"}">${prof != null ? fmtMoney(prof) : "—"}</div></div>
        </div>
      </div>
    </div>`;
}

function openStreamerShowcase(cards, title = "Card Spotlight") {
  if (!cards || !cards.length) { showToast("Select at least one card first."); return; }
  showcaseCards = cards;
  showcaseIdx = 0;
  showcaseBack = false;
  showcaseGridMode = cards.length > 1;
  $("showcase-modal-title").textContent = title;
  renderStreamerShowcase();
  $("showcase-modal").style.display = "flex";
}

/* ---------------- HOME DASHBOARD ---------------- */
async function loadHome(pushHistory = true, scrollMode = "top") {
  if (scrollMode === "preserve") state._preserveScrollY = window.scrollY || 0;
  switchView("view-home", { view: "home", hash: "#home" }, pushHistory, scrollMode);
  const sort = $("sort-select").value;
  const company = $("filter-company").value;
  const status = $("filter-status").value;

  let stats, subs;
  try {
    [stats, subs] = await Promise.all([
      apiJson(`/api/stats?t=${Date.now()}`),
      apiJson(`/api/submissions?sort=${encodeURIComponent(sort)}&company=${encodeURIComponent(company)}&status=${encodeURIComponent(status)}`),
    ]);
  } catch (err) {
    showToast(`Failed to load submissions: ${err.message}`);
    const g = $("submissions-grid");
    if (g) g.innerHTML = `<div class="panel" style="grid-column:1/-1;color:#f87171;">Error loading database: ${escapeHtml(err.message)}</div>`;
    return;
  }
  state.submissions = subs || [];
  if (company === "ALL" && status === "ALL") {
    state.allSubmissions = subs || [];
  }

  $("stat-completed").textContent = stats.completed_grading;
  $("stat-total-cards").textContent = `${stats.total_cards} total cards tracked`;
  $("stat-grading").textContent = stats.still_grading;
  $("stat-subs-count").textContent = `${stats.total_submissions} submissions`;
  $("stat-gem-rate").textContent = `${Number(stats.gem_rate || 0).toFixed(1)}%`;
  $("stat-gem-sub").textContent = `${stats.gem_10_count || 0} of ${stats.graded_with_grade_count || 0} graded hit 10`;
  $("stat-total-cost").textContent = fmtMoney(stats.total_collective_cost);
  $("stat-cost-breakdown").textContent = `Acq ${fmtMoney(stats.total_acquisition_cost)} • Grade ${fmtMoney(stats.total_grading_cost)} • Ship ${fmtMoney(stats.total_shipping_cost)}`;
  $("stat-total-sold").textContent = fmtMoney(stats.total_sold_revenue);
  $("stat-sold-count").textContent = `${stats.sold_cards} sold • Card Values: ${fmtMoney(stats.total_card_values ?? stats.total_market_value_unsold)}`;

  const profitEl = $("stat-profit");
  profitEl.textContent = fmtMoney(stats.realized_profit);
  profitEl.className = `stat-value ${stats.realized_profit >= 0 ? "profit-pos" : "profit-neg"}`;
  const unEl = $("stat-unrealized-profit");
  if (unEl) {
    const unVal = Number(stats.total_est_profit_unsold || 0);
    unEl.textContent = `Unrealized (Unsold/Hold): ${unVal >= 0 ? "+" : ""}${fmtMoney(unVal)}`;
    unEl.style.color = unVal >= 0 ? "var(--green, #10b981)" : "var(--danger, #f87171)";
  }
  $("stat-net-overall").textContent = `Net cash vs. all costs: ${fmtMoney(stats.net_overall)}`;

  if ($("stat-not-shipped")) {
    $("stat-not-shipped").textContent = stats.not_submitted_cards ?? 0;
    $("stat-not-shipped-sub").textContent = `${stats.not_shipped_subs ?? 0} Not Shipped sub${(stats.not_shipped_subs ?? 0) === 1 ? "" : "s"}`;
  }
  if ($("stat-roi")) {
    const oRoi = Number(stats.overall_roi_pct || 0);
    const rRoi = Number(stats.realized_roi_pct || 0);
    const uRoi = Number(stats.unsold_est_roi_pct || 0);
    $("stat-roi").textContent = `${oRoi >= 0 ? "+" : ""}${oRoi.toFixed(1)}%`;
    $("stat-roi").className = `stat-value ${oRoi >= 0 ? "profit-pos" : "profit-neg"}`;
    $("stat-roi-sub").textContent = `Realized: ${rRoi >= 0 ? "+" : ""}${rRoi.toFixed(1)}% • Unsold Est.: ${uRoi >= 0 ? "+" : ""}${uRoi.toFixed(1)}%`;
  }

  renderTopSlabShowcase(stats.top_profitable_card);

  const progPanel = $("progress-panel");
  if (stats.total_cards > 0) {
    progPanel.style.display = "block";
    const soldCnt = stats.sold_cards;
    const gradedUnsoldCnt = Math.max(0, stats.completed_grading - soldCnt);
    const gradingCnt = stats.still_grading;
    const notSubCnt = stats.not_submitted_cards || 0;
    const total = stats.total_cards;
    const pct = (n) => ((n / total) * 100).toFixed(1);

    $("prog-sold").style.width = `${(soldCnt / total) * 100}%`;
    $("prog-sold").title = `Green — Sold: ${soldCnt} card${soldCnt === 1 ? "" : "s"} (${pct(soldCnt)}%)`;
    $("prog-graded").style.width = `${(gradedUnsoldCnt / total) * 100}%`;
    $("prog-graded").title = `Blue — Unsold / Hold / Listed: ${gradedUnsoldCnt} card${gradedUnsoldCnt === 1 ? "" : "s"} (${pct(gradedUnsoldCnt)}%)`;
    $("prog-grading").style.width = `${(gradingCnt / total) * 100}%`;
    $("prog-grading").title = `Orange — In Grading: ${gradingCnt} card${gradingCnt === 1 ? "" : "s"} (${pct(gradingCnt)}%)`;
    if ($("prog-not-submitted")) {
      $("prog-not-submitted").style.width = `${(notSubCnt / total) * 100}%`;
      $("prog-not-submitted").title = `Purple — Not Submitted / Preload: ${notSubCnt} card${notSubCnt === 1 ? "" : "s"} (${pct(notSubCnt)}%)`;
    }
    $("progress-legend").innerHTML = `
      <span><span class="legend-dot" style="background:#10b981;"></span>${soldCnt} Sold</span>
      <span style="margin-left:10px;"><span class="legend-dot" style="background:var(--primary);"></span>${gradedUnsoldCnt} Unsold / Hold / Listed</span>
      <span style="margin-left:10px;"><span class="legend-dot" style="background:#f59e0b;"></span>${gradingCnt} In Grading</span>
      ${notSubCnt > 0 ? `<span style="margin-left:10px;"><span class="legend-dot" style="background:#a855f7;"></span>${notSubCnt} Not Submitted</span>` : ""}
    `;
  } else {
    progPanel.style.display = "none";
  }

  const grid = $("submissions-grid");
  grid.innerHTML = "";

  const addTile = document.createElement("div");
  addTile.className = "tile tile-add";
  addTile.innerHTML = `
    <div class="tile-add-plus"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg></div>
    <div class="tile-add-label">New Submission</div>
    <div class="muted">Click or drop file / photos here</div>
  `;
  addTile.addEventListener("click", startNewSubmissionWizard);
  addTile.addEventListener("dragover", (e) => {
    e.preventDefault();
    addTile.classList.add("drag-over");
  });
  addTile.addEventListener("dragleave", () => addTile.classList.remove("drag-over"));
  addTile.addEventListener("drop", async (e) => {
    e.preventDefault();
    addTile.classList.remove("drag-over");
    const files = Array.from(e.dataTransfer?.files || []);
    if (!files.length) return;
    startNewSubmissionWizard(true);
    const allImgs = files.every((f) => (f.type || "").startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(f.name || ""));
    if (allImgs && files.length > 1) {
      queueWizardPhotos(files);
      showToast(`Queued ${files.length} photos — enter submission details & options, then click Import Photos!`);
      $("wizard-photo-import-box")?.scrollIntoView({ behavior: "smooth", block: "center" });
    } else {
      const f = files[0];
      window._pendingUnifiedFile = f;
      if ($("wiz-unified-drop-hint")) {
        $("wiz-unified-drop-hint").textContent = `📄 Ready: ${f.name} — set details/options above, then click Import & Auto-Detect`;
      }
      try {
        const detected = await detectFileImportType(f);
        if (detected.company && !$("sub-company").value.trim()) {
          $("sub-company").value = detected.company;
          document.querySelectorAll(".company-option").forEach((b) => b.classList.toggle("active", b.dataset.company === detected.company));
        }
      } catch (_) {}
      showToast(`Loaded ${f.name} — enter submission details & options, then click Import & Auto-Detect!`);
      $("wizard-unified-import-box")?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });
  grid.appendChild(addTile);

  const borderColors = getSubBorderColors();
  for (const s of subs) {
    const tile = document.createElement("div");
    tile.className = "tile";
    if (s.status === "Completed" && !borderColors.noCompleted) {
      tile.classList.add("has-custom-outline");
      tile.style.setProperty("--tile-outline", borderColors.completed);
    } else if (s.status === "Partially Graded" && !borderColors.noPartial) {
      tile.classList.add("has-custom-outline");
      tile.style.setProperty("--tile-outline", borderColors.partial);
    } else if (s.status === "In Grading" && !borderColors.noInGrading) {
      tile.classList.add("has-custom-outline");
      tile.style.setProperty("--tile-outline", borderColors.inGrading);
    } else if (s.status === "Not Shipped" && !borderColors.noNotShipped) {
      tile.classList.add("has-custom-outline");
      tile.style.setProperty("--tile-outline", borderColors.notShipped);
    }
    const isListMode = (localStorage.getItem("tcg_view_mode") || "cards") === "list";
    const thumbList = s.preview_images;
    const thumbsHtml = thumbList.length
      ? thumbList.map((p) => `<img src="${resolveImgSrc(p)}" alt="Card" class="home-tile-thumb" />`).join("")
      : `<div class="tile-thumbs-empty">No card photos yet</div>`;

    const profitClass = s.realized_profit >= 0 ? "profit-pos" : "profit-neg";
    const gemPill = s.graded_with_grade_count > 0
      ? `<span class="pill pill-gem">Gem ${s.gem_rate}%</span>`
      : "";
    const remSell = s.remaining_to_sell != null ? Number(s.remaining_to_sell) : Math.max(0, Number(s.card_count || 0) - Number(s.sold_count || 0));
    const trailingPill = s.card_count > 0
      ? (remSell === 0
          ? `<span class="pill" style="border-color:var(--green,#10b981);color:var(--green,#10b981);font-weight:700;">✅ All Sold</span>`
          : (remSell <= 5 && s.sold_count > 0
              ? `<span class="pill" style="border-color:var(--accent);color:var(--accent);font-weight:700;">⏳ ${remSell} Trailing</span>`
              : ""))
      : "";
    const gd = calcGradingDays(s.grading_started_date, s.grading_finished_date);
    const gradingDaysPill = gd
      ? `<span class="pill pill-grading-days" title="Grading started ${escapeHtml(s.grading_started_date)}${s.grading_finished_date ? ` • Finished ${escapeHtml(s.grading_finished_date)}` : ""}">${gd.stopped ? "✓" : "⏱️"} ${gd.biz} biz • ${gd.cal} cal days</span>`
      : "";

    tile.innerHTML = `
      <div>
        <div class="tile-header">
          <div class="tile-top">
            <span class="badge badge-${s.submit_channel === "eBay" ? "eBay" : s.company}">${s.submit_channel === "eBay" ? "eBay" : s.company}</span>
            <div class="tile-top-badges">
              ${gemPill}
              ${trailingPill}
              <span class="pill">${s.status}</span>
            </div>
          </div>
          <div class="tile-sub-row">
            <div class="tile-days-slot">${gradingDaysPill}</div>
            <div class="tile-card-actions">
              <button type="button" class="btn-sub-delete-tile btn-sub-rename-tile" data-sub-id="${s.id}" title="Rename Submission">${SVG_PENCIL}</button>
              <button type="button" class="btn-sub-delete-tile btn-sub-del-action" data-sub-id="${s.id}" title="Delete Submission">${SVG_TRASH}</button>
            </div>
          </div>
        </div>
        <div class="tile-title">${escapeHtml(s.title)}</div>
        <div class="tile-meta">
          ${s.submitted_date || "No date"}${s.submission_number ? ` • #${escapeHtml(s.submission_number)}` : ""}${s.submit_channel ? ` • via ${escapeHtml(s.submit_channel)}` : ""}
        </div>
        <div class="tile-thumbs">${thumbsHtml}</div>
      </div>
      <div class="tile-footer">
        <span><strong>${s.card_count}</strong> cards (${remSell === 0 && s.card_count > 0 ? `all sold` : `${remSell} not sold`}${s.grading_count > 0 ? ` • ${s.grading_count} grading` : ""}${s.not_submitted_count > 0 ? ` • ${s.not_submitted_count} preload` : ""})</span>
        <span>
          Cost <strong>${fmtMoney(s.total_cost)}</strong>
          ${s.sold_count > 0 ? ` • <span class="${profitClass}">${fmtMoney(s.realized_profit)}</span>` : ""}
        </span>
      </div>
    `;
    const renBtn = tile.querySelector(".btn-sub-rename-tile");
    if (renBtn) {
      renBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const titleEl = tile.querySelector(".tile-title");
        activateInlineRename(titleEl, s.title, async (newTitle) => {
          await apiJson(`/api/submissions/${s.id}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: newTitle }),
          });
          s.title = newTitle;
          showToast("Submission renamed!");
        });
      });
    }
    const delBtn = tile.querySelector(".btn-sub-del-action");
    if (delBtn) {
      delBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        if (!confirm(`Delete submission "${s.title}" and all its cards/photos?`)) return;
        await apiJson(`/api/submissions/${s.id}`, { method: "DELETE" });
        showToast("Submission deleted.");
        loadHome(false, "restore");
      });
    }
    tile.querySelectorAll("img.home-tile-thumb").forEach((imgEl) => {
      const previewBox = $("thumb-hover-preview");
      const previewImg = $("thumb-hover-img");
      const posFn = (ev) => {
        if (!previewBox) return;
        const pad = 18;
        const boxW = previewBox.offsetWidth || 320;
        const boxH = previewBox.offsetHeight || 420;
        let left = ev.clientX + pad;
        if (left + boxW > window.innerWidth - 12) left = Math.max(12, ev.clientX - boxW - pad);
        let top = Math.max(12, Math.min(window.innerHeight - boxH - 12, ev.clientY - boxH / 2));
        previewBox.style.left = `${left}px`;
        previewBox.style.top = `${top}px`;
      };
      imgEl.addEventListener("mouseenter", (ev) => {
        if (!previewBox || !previewImg) return;
        previewImg.src = imgEl.src;
        previewBox.style.display = "block";
        posFn(ev);
      });
      imgEl.addEventListener("mousemove", posFn);
      imgEl.addEventListener("mouseleave", () => { if (previewBox) previewBox.style.display = "none"; });
    });
    tile.addEventListener("click", () => openSubmission(s.id));
    grid.appendChild(tile);
  }
}

/* ---------------- NEW SUBMISSION WIZARD ---------------- */
function startNewSubmissionWizard(pushHistory = true) {
  state.wizardSubId = null;
  state.wizardSubCompany = "";
  state.wizardCardsAdded = 0;
  $("wizard-title").textContent = "New Grading Submission";
  $("wizard-subtitle").textContent = "Step 1: Choose grading company and submission details";
  $("wizard-step-1").style.display = "grid";
  $("wizard-step-2").style.display = "none";
  $("sub-title").value = "";
  $("sub-number").value = "";
  $("sub-date").value = new Date().toISOString().slice(0, 10);
  $("sub-notes").value = "";
  if ($("sub-not-shipped")) $("sub-not-shipped").checked = false;
  if ($("sub-ch-fanatics")) $("sub-ch-fanatics").checked = false;
  if ($("sub-ch-gamestop")) $("sub-ch-gamestop").checked = false;
  if ($("wiz-cert-doc-file")) $("wiz-cert-doc-file").value = "";
  if ($("wiz-auto-pull-certs")) $("wiz-auto-pull-certs").checked = false;
  if ($("sub-default-language")) $("sub-default-language").value = "";
  if ($("wiz-unified-drop-hint")) $("wiz-unified-drop-hint").textContent = "📂 Drag & drop a submission file or eBay Paid & Shipped CSV here, or click to browse";
  if ($("btn-wiz-ebay-bookkeeping")) $("btn-wiz-ebay-bookkeeping").style.display = "none";
  if (typeof clearWizardPhotoQueue === "function") clearWizardPhotoQueue();
  switchView("view-wizard", { view: "wizard", hash: "#wizard" }, pushHistory);
}

function resetWizardCardForm() {
  $("wizard-card-form").reset();
  if ($("wiz-card-qty")) $("wiz-card-qty").value = "1";
  $("wiz-acq-cost").value = "";
  $("wiz-grade-cost").value = "";
  $("wiz-ship-cost").value = "";
  $("wiz-preview-front").innerHTML = "";
  $("wiz-preview-back").innerHTML = "";
}

function bindImagePreview(inputId, previewId) {
  $(inputId).addEventListener("change", (e) => {
    const file = e.target.files[0];
    const box = $(previewId);
    if (!file) {
      box.innerHTML = "";
      return;
    }
    const url = URL.createObjectURL(file);
    box.innerHTML = `<img src="${url}" alt="Preview" />`;
  });
}

/* ---------------- SUBMISSION DETAIL ---------------- */
async function pullValueForCardInSub(cardId, btnEl) {
  btnEl.disabled = true;
  btnEl.textContent = "Pulling...";
  try {
    const res = await apiJson(`/api/cards/${cardId}/fetch-value`, { method: "POST" });
    showToast(res.message);
    if (res.success) {
      openSubmission(state.currentSubId, false, "preserve");
    }
  } catch (err) {
    showToast(err.message);
  } finally {
    btnEl.disabled = false;
    btnEl.textContent = "💲 Pull Value";
  }
}

function attachHoverPreviewToThumb(thumbEl) {
  if (!thumbEl) return;
  const previewBox = $("thumb-hover-preview");
  const previewImg = $("thumb-hover-img");
  const positionPreview = (ev) => {
    if (!previewBox) return;
    const pad = 18;
    const boxW = previewBox.offsetWidth || 320;
    const boxH = previewBox.offsetHeight || 420;
    let left = ev.clientX + pad;
    if (left + boxW > window.innerWidth - 12) left = Math.max(12, ev.clientX - boxW - pad);
    let top = ev.clientY - boxH / 2;
    top = Math.max(12, Math.min(window.innerHeight - boxH - 12, top));
    previewBox.style.left = `${left}px`;
    previewBox.style.top = `${top}px`;
  };
  thumbEl.addEventListener("mouseenter", (ev) => {
    if (!previewBox || !previewImg) return;
    previewImg.src = thumbEl.src;
    previewBox.style.display = "block";
    positionPreview(ev);
  });
  thumbEl.addEventListener("mousemove", positionPreview);
  thumbEl.addEventListener("mouseleave", () => {
    if (previewBox) previewBox.style.display = "none";
  });
}

function renderReadOnlyCardsList(container, cardsList, emptyMsg) {
  container.innerHTML = "";
  if (!cardsList.length) {
    container.innerHTML = `<div class="muted">${escapeHtml(emptyMsg)}</div>`;
    return;
  }
  for (const c of cardsList) {
    const isGraded = c.status !== "In Grading";
    const thumb = isGraded ? (c.cert_front_image || c.raw_front_image) : (c.raw_front_image || c.cert_front_image);
    const thumbHtml = thumb
      ? `<img class="card-thumb" src="${resolveImgSrc(thumb)}" alt="${escapeHtml(c.card_name)}" />`
      : `<div class="card-thumb-empty">No Photo</div>`;

    const tile = document.createElement("div");
    tile.className = "card-row-tile";
    tile.innerHTML = `
      ${thumbHtml}
      <div class="card-row-info">
        <div class="card-row-title">${escapeHtml(c.card_name)}</div>
        <div class="card-row-sub">
          <span class="badge badge-${c.submission_company}">${escapeHtml(c.submission_company)}</span>
          ${escapeHtml(c.submission_title || "")} • ${escapeHtml(c.set_name || "")}${c.card_number && String(c.card_number).replace(/^#+/, "").trim() ? ` #${escapeHtml(String(c.card_number).replace(/^#+/, "").trim())}` : ""}
        </div>
        <div class="card-row-meta">
          <span class="pill">${escapeHtml(c.status)}</span>
          ${c.actual_grade ? `<span class="pill">Grade: ${escapeHtml(c.actual_grade)}</span>` : ""}
          ${c.cert_number ? `<span class="pill" style="border-color:var(--primary);color:var(--primary);font-weight:700;">Cert #${escapeHtml(c.cert_number)}</span>` : ""}
          ${c.pop_report ? `<span class="pill pill-pop" style="border-color:var(--accent);color:var(--accent);font-weight:700;">Pop ${escapeHtml(String(c.pop_report).replace(/^pop\s*/i, "").trim())}</span>` : ""}
          ${c.status === "Sold" && c.sale_source ? `<span class="pill" style="border-color:var(--green, #10b981);color:var(--green, #10b981);">${escapeHtml(c.sale_source)}</span>` : ""}
        </div>
        <div class="card-row-numbers">
          <span>Cost: <strong>${fmtMoney(c.total_cost)}</strong></span>
          ${c.market_value != null && c.status !== "Sold" ? `<span style="color:var(--primary);font-weight:700;">Value: ${fmtMoney(c.market_value)}</span>` : ""}
          ${c.est_profit != null && c.status !== "Sold" ? `<span class="${c.est_profit >= 0 ? "profit-pos" : "profit-neg"}" style="font-weight:700;">Est. Profit: ${fmtMoney(c.est_profit)}</span>` : ""}
          ${c.profit != null ? `<span class="${c.profit >= 0 ? "profit-pos" : "profit-neg"}">Profit: ${fmtMoney(c.profit)}</span>` : ""}
        </div>
      </div>
    `;
    attachHoverPreviewToThumb(tile.querySelector("img.card-thumb"));
    tile.addEventListener("click", () => openCardDetail(c.id));
    container.appendChild(tile);
  }
}

async function openAllCardsView(pushHistory = true, scrollMode = "top") {
  switchView("view-all-cards", { view: "all-cards", hash: "#all-cards" }, pushHistory, scrollMode);
  const cards = await apiJson("/api/cards");
  state.allCardsCache = cards || [];
  state.allCardsGradeFilter = "ALL";
  if ($("all-cards-search")) $("all-cards-search").value = "";
  if ($("all-cards-company")) $("all-cards-company").value = "ALL";
  state.allCardsSelectedLanguages.clear();
  syncMultiLangDropdownUI("all-cards-lang-btn", "all-cards-lang-menu", state.allCardsSelectedLanguages);
  if ($("all-cards-sort")) $("all-cards-sort").value = "default";
  renderGradeFilterPills($("all-cards-grade-pills"), state.allCardsCache, "ALL", (g) => {
    state.allCardsGradeFilter = g;
    applyAllCardsFilterAndSort();
  });
  applyAllCardsFilterAndSort();
}

function matchesPopQuery(card, q) {
  const m = (q || "").trim().toLowerCase().match(/^pop\s*:?\s*(\d+)$/);
  if (m) {
    const target = parseInt(m[1], 10);
    const pm = String(card.pop_report || "").replace(/,/g, "").match(/(\d+)/);
    return pm ? parseInt(pm[1], 10) === target : false;
  }
  if ((q || "").trim().toLowerCase() === "pop") {
    return Boolean((card.pop_report || "").trim());
  }
  return null;
}

function applyAllCardsFilterAndSort() {
  const q = ($("all-cards-search")?.value || "").trim().toLowerCase();
  const comp = $("all-cards-company")?.value || "ALL";
  const langSet = state.allCardsSelectedLanguages || new Set();
  const sortMode = $("all-cards-sort")?.value || "default";
  const gFilter = state.allCardsGradeFilter || "ALL";

  let list = [...(state.allCardsCache || [])];
  if (comp !== "ALL") list = list.filter((c) => c.submission_company === comp);
  if (langSet.size > 0) {
    const lowerLangs = new Set(Array.from(langSet).map((l) => l.toLowerCase()));
    list = list.filter((c) => lowerLangs.has((c.language || "").toLowerCase()));
  }
  if (gFilter !== "ALL") list = list.filter((c) => (c.actual_grade || "").trim() === gFilter);
  if (q) {
    list = list.filter((c) => {
      const popMatch = matchesPopQuery(c, q);
      if (popMatch !== null) return popMatch;
      const hay = [
        c.card_name, c.set_name, c.card_number, c.card_year, c.language, c.actual_grade,
        c.cert_number, c.pop_report, c.status, c.submission_title, c.submission_company, c.curated_date, c.notes,
      ].join(" ").toLowerCase();
      const qNorm = q.replace(/^#+/, "").trim();
      return hay.includes(q) || (qNorm && hay.includes(qNorm));
    });
  }

  if (sortMode === "grade_desc") list.sort((a, b) => gradeNumericScore(b.actual_grade) - gradeNumericScore(a.actual_grade));
  else if (sortMode === "name_asc") list.sort((a, b) => String(a.card_name || "").localeCompare(String(b.card_name || "")));
  else if (sortMode === "value_desc") list.sort((a, b) => Number(b.market_value ?? -1) - Number(a.market_value ?? -1));
  else if (sortMode === "profit_desc") {
    const pVal = (c) => (c.profit != null ? Number(c.profit) : (c.est_profit != null ? Number(c.est_profit) : -999999));
    list.sort((a, b) => pVal(b) - pVal(a));
  } else if (sortMode === "cert_asc") list.sort((a, b) => String(a.cert_number || "zzzz").localeCompare(String(b.cert_number || "zzzz")));

  if ($("all-cards-count-meta")) {
    $("all-cards-count-meta").textContent = `Showing ${list.length} of ${state.allCardsCache.length} cards across all submissions (read-only; click any card to open & edit).`;
  }
  renderReadOnlyCardsList($("all-cards-list"), list, "No cards match your filters.");
}

async function openSubmission(subId, pushHistory = true, scrollMode = "top") {
  if (scrollMode === "preserve") state._preserveScrollY = window.scrollY || 0;
  const prevY = window.scrollY || 0;
  const sameSub = state.currentSubId === subId && (state.currentSubCards || []).length > 0;
  state.currentSubId = subId;
  if (sameSub) {
    switchView("view-submission", { view: "submission", subId, hash: `#submission/${subId}` }, pushHistory, scrollMode);
  }
  const sub = await apiJson(`/api/submissions/${subId}`);
  if (!sameSub) {
    switchView("view-submission", { view: "submission", subId, hash: `#submission/${subId}` }, pushHistory, scrollMode);
  }
  if (scrollMode === "preserve") {
    requestAnimationFrame(() => window.scrollTo(0, prevY));
  }

  const badge = $("detail-sub-badge");
  badge.textContent = sub.company;
  badge.className = `badge badge-${sub.company}`;
  $("detail-sub-title").textContent = sub.title;
  const subGd = calcGradingDays(sub.grading_started_date, sub.grading_finished_date);
  $("detail-sub-meta").textContent = `${sub.submitted_date || "No date"}${sub.submission_number ? ` • Order #${sub.submission_number}` : ""}${sub.submit_channel ? ` • via ${sub.submit_channel}` : ""}${sub.notes ? ` • ${sub.notes}` : ""}`;
  $("detail-sub-status").value = sub.status;

  const timerCard = $("sub-grading-timer-card");
  if (timerCard) {
    timerCard.classList.toggle("is-stopped", Boolean(subGd && subGd.stopped));
    const infoTip = `<span class="info-tip" data-tip="Business days exclude weekends and US federal holidays. Calendar days count every day from Date Grading Started until Date Grading Finished (or today if still in grading).">ⓘ</span>`;
    const editBtn = `<button type="button" class="grading-timer-edit-btn" id="btn-edit-grading-dates" title="Edit Grading Start & Finish Dates">${SVG_PENCIL} Edit Dates</button>`;
    if (subGd) {
      timerCard.innerHTML = `
        <div class="grading-timer-head">
          <span class="grading-timer-title">${subGd.stopped ? "✓ Grading Completed" : "⏱️ Grading Turnaround"} ${infoTip}</span>
          ${editBtn}
        </div>
        <div class="grading-timer-metrics">
          <div class="grading-timer-stat is-primary">
            <span class="grading-timer-val">${subGd.biz}</span>
            <span class="grading-timer-lbl">Business Day${subGd.biz === 1 ? "" : "s"}</span>
          </div>
          <div class="grading-timer-stat">
            <span class="grading-timer-val">${subGd.cal}</span>
            <span class="grading-timer-lbl">Calendar Day${subGd.cal === 1 ? "" : "s"}</span>
          </div>
        </div>
        <div class="grading-timer-foot">
          <span>Started: <strong>${escapeHtml(sub.grading_started_date)}</strong></span>
          <span>${sub.grading_finished_date ? `Finished: <strong>${escapeHtml(sub.grading_finished_date)}</strong>` : "Active timer"}</span>
        </div>
      `;
    } else {
      timerCard.innerHTML = `
        <div class="grading-timer-head">
          <span class="grading-timer-title">⏱️ Grading Turnaround ${infoTip}</span>
          ${editBtn}
        </div>
        <div class="grading-timer-empty">No grading start date set yet. Click <strong>Edit Dates</strong> to start tracking business &amp; calendar days.</div>
      `;
    }
  }

  const cards = sub.cards || [];
  const completed = cards.filter((c) => c.status !== "In Grading" && c.status !== "Not Submitted").length;
  const grading = cards.filter((c) => c.status === "In Grading" || c.status === "Not Submitted").length;
  const totalCost = cards.reduce((acc, c) => acc + (c.total_cost || 0), 0);
  const totalSold = cards.filter((c) => c.status === "Sold" && c.sold_price != null).reduce((acc, c) => acc + Number(c.sold_price), 0);
  const totalProfit = cards.filter((c) => c.profit != null).reduce((acc, c) => acc + Number(c.profit), 0);
  const fmtRoi = (v) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${Number(v).toFixed(1)}%`);

  $("detail-sub-stats").innerHTML = `
    <span><strong>${cards.length}</strong> Cards</span>
    <span><strong>${cards.filter((c) => c.status !== "Sold").length}</strong> Not Sold</span>
    <span><strong>${completed}</strong> Completed</span>
    <span><strong>${grading}</strong> Pending / In Grading</span>
    <span>Total Cost: <strong>${fmtMoney(totalCost)}</strong></span>
    <span>Unsold Est. Value: <strong>${fmtMoney(sub.total_market_value_unsold || 0)}</strong></span>
    <span>Sold Revenue: <strong>${fmtMoney(totalSold)}</strong></span>
    <span>Est. Profit (Unsold/Hold): <strong class="${(sub.total_est_profit_unsold || 0) >= 0 ? "profit-pos" : "profit-neg"}">${fmtMoney(sub.total_est_profit_unsold || 0)}</strong></span>
    <span>Realized Profit (Sold): <strong class="${totalProfit >= 0 ? "profit-pos" : "profit-neg"}">${fmtMoney(totalProfit)}</strong></span>
    ${sub.est_roi_pct != null ? `<span>Est. ROI: <strong class="${sub.est_roi_pct >= 0 ? "profit-pos" : "profit-neg"}">${fmtRoi(sub.est_roi_pct)}</strong></span>` : ""}
    ${sub.realized_roi_pct != null ? `<span>Realized ROI: <strong class="${sub.realized_roi_pct >= 0 ? "profit-pos" : "profit-neg"}">${fmtRoi(sub.realized_roi_pct)}</strong></span>` : ""}
    ${sub.overall_roi_pct != null ? `<span>Overall Sub ROI: <strong class="${sub.overall_roi_pct >= 0 ? "profit-pos" : "profit-neg"}">${fmtRoi(sub.overall_roi_pct)}</strong></span>` : ""}
  `;

  const bdPanel = $("detail-grade-breakdown");
  if (sub.graded_with_grade_count > 0) {
    bdPanel.style.display = "block";
    const pillsHtml = (sub.grade_breakdown || [])
      .map(
        (b) =>
          `<span class="grade-pill ${b.is_gem ? "is-gem" : ""}">${escapeHtml(b.grade)}: ${b.pct}% (${b.count})</span>`
      )
      .join("");
    bdPanel.innerHTML = `
      <div class="progress-header" style="margin-bottom:4px;">
        <span class="progress-title">Submission Gem Rate &amp; Grade Breakdown</span>
        <span class="pill pill-gem">Gem Rate (10s): <strong>${sub.gem_rate}%</strong> (${sub.gem_10_count} / ${sub.graded_with_grade_count})</span>
      </div>
      <div class="breakdown-pills">${pillsHtml}</div>
    `;
  } else {
    bdPanel.style.display = "none";
  }

  state.currentSubData = sub;
  state.currentSubCards = cards;
  state.selectedCardIds = new Set();
  if (scrollMode !== "preserve") {
    state.bulkSelectMode = false;
  }
  state.subFilterMode = "all";
  state.subGradeFilter = "ALL";
  if ($("sub-card-search")) $("sub-card-search").value = "";
  state.subSelectedLanguages.clear();
  syncMultiLangDropdownUI("sub-lang-btn", "sub-lang-menu", state.subSelectedLanguages);
  renderGradeFilterPills($("sub-grade-pills"), cards, "ALL", (g) => {
    state.subGradeFilter = g;
    applySubCardFilterAndSort();
  });
  if ($("sub-card-sort")) $("sub-card-sort").value = "default";
  document.querySelectorAll("#sub-filter-pills .filter-pill").forEach((p) => p.classList.toggle("active", p.dataset.filter === "all"));
  updateBulkSelectionBar();
  applySubCardFilterAndSort();
}

function updateBulkSelectionBar() {
  const bar = $("sub-bulk-bar");
  const cntEl = $("sub-bulk-count");
  const toggleBtn = $("btn-toggle-bulk-mode");
  if (!bar || !cntEl) return;
  const n = state.selectedCardIds.size;
  bar.style.display = state.bulkSelectMode ? "flex" : "none";
  cntEl.textContent = `${n} card${n === 1 ? "" : "s"} selected`;
  if (toggleBtn) {
    toggleBtn.textContent = state.bulkSelectMode ? "✕ Exit Bulk Mode" : "☑️ Bulk Actions";
  }
}

function gradeNumericScore(g) {
  const s = String(g || "").trim().toLowerCase();
  if (!s) return -1;
  if (s.includes("black") && s.includes("10")) return 10.5;
  if (s.includes("pristine") && s.includes("10")) return 10.3;
  const m = s.match(/(\d+(?:\.\d+)?)/);
  return m ? Number(m[1]) : 0;
}

function renderGradeFilterPills(container, cardsList, activeGrade, onSelect) {
  if (!container) return;
  const grades = Array.from(new Set((cardsList || []).map((c) => (c.actual_grade || "").trim()).filter(Boolean)));
  if (!grades.length) {
    container.style.display = "none";
    container.innerHTML = "";
    return;
  }
  grades.sort((a, b) => gradeNumericScore(b) - gradeNumericScore(a) || a.localeCompare(b));
  container.style.display = "flex";
  container.innerHTML = "";

  const makePill = (label, val) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `filter-pill ${activeGrade === val ? "active" : ""}`;
    btn.textContent = label;
    btn.addEventListener("click", () => {
      container.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      onSelect(val);
    });
    return btn;
  };

  container.appendChild(makePill("All Grades", "ALL"));
  for (const g of grades) {
    container.appendChild(makePill(`Grade ${g}`, g));
  }
}

function applySubCardFilterAndSort() {
  const q = ($("sub-card-search")?.value || "").trim().toLowerCase();
  const sortMode = $("sub-card-sort")?.value || "default";

  let list = [...(state.currentSubCards || [])];
  const gFilter = state.subGradeFilter || "ALL";
  if (gFilter !== "ALL") list = list.filter((c) => (c.actual_grade || "").trim() === gFilter);
  const subLangSet = state.subSelectedLanguages || new Set();
  if (subLangSet.size > 0) {
    const lowerSubLangs = new Set(Array.from(subLangSet).map((l) => l.toLowerCase()));
    list = list.filter((c) => lowerSubLangs.has((c.language || "").toLowerCase()));
  }
  const f = state.subFilterMode || "all";
  if (f === "trailing") list = list.filter((c) => c.status !== "Sold");
  else if (f === "complete") list = list.filter((c) => c.status !== "In Grading" && c.status !== "Not Submitted");
  else if (f === "not_submitted") list = list.filter((c) => c.status === "Not Submitted");
  else if (f === "in_grading") list = list.filter((c) => c.status === "In Grading");
  else if (f === "unsold") list = list.filter((c) => c.status === "Unsold");
  else if (f === "listed") list = list.filter((c) => c.status === "Listed");
  else if (f === "hold") list = list.filter((c) => c.status === "Hold");
  else if (f === "sold") list = list.filter((c) => c.status === "Sold");
  else if (f === "has_cert") list = list.filter((c) => Boolean((c.cert_number || "").trim()));
  else if (f === "no_cert") list = list.filter((c) => !((c.cert_number || "").trim()));
  else if (f === "no_scan") list = list.filter((c) => !c.cert_front_image);

  if (q) {
    const tokens = q.split(/[\s,;\n]+/).map((t) => t.replace(/^#+/, "").trim()).filter(Boolean);
    const isMultiCert = tokens.length >= 2 && tokens.every((t) => /^\d{5,14}$/.test(t));
    if (isMultiCert) {
      const certSet = new Set(tokens);
      list = list.filter((c) => certSet.has((c.cert_number || "").trim().toLowerCase()));
    } else {
      list = list.filter((c) => {
        const popMatch = matchesPopQuery(c, q);
        if (popMatch !== null) return popMatch;
        const hay = [
          c.card_name, c.set_name, c.card_number, c.card_year, c.language,
          c.actual_grade, c.cert_number, c.pop_report, c.status, c.notes, c.curated_date,
        ].join(" ").toLowerCase();
        const qNorm = q.replace(/^#+/, "").trim();
        return hay.includes(q) || (qNorm && hay.includes(qNorm));
      });
    }
  }

  const statusOrder = { "In Grading": 1, "Unsold": 2, "Hold": 3, "Listed": 4, "Sold": 5 };
  if (sortMode === "status") {
    list.sort((a, b) => (statusOrder[a.status] || 9) - (statusOrder[b.status] || 9) || a.id - b.id);
  } else if (sortMode === "grade_desc") {
    list.sort((a, b) => gradeNumericScore(b.actual_grade) - gradeNumericScore(a.actual_grade));
  } else if (sortMode === "name_asc") {
    list.sort((a, b) => String(a.card_name || "").localeCompare(String(b.card_name || "")));
  } else if (sortMode === "value_desc") {
    list.sort((a, b) => Number(b.market_value ?? -1) - Number(a.market_value ?? -1));
  } else if (sortMode === "profit_desc") {
    const pVal = (c) => (c.profit != null ? Number(c.profit) : (c.est_profit != null ? Number(c.est_profit) : -999999));
    list.sort((a, b) => pVal(b) - pVal(a));
  } else if (sortMode === "cert_asc") {
    list.sort((a, b) => String(a.cert_number || "zzzz").localeCompare(String(b.cert_number || "zzzz")));
  }

  renderSubmissionCards(list);
}

async function openMoveCardModal(cardIds) {
  if (!cardIds || !cardIds.length) return;
  state.moveTargetIds = cardIds;
  $("move-modal-title").textContent = cardIds.length === 1 ? "Move Card to Submission" : `Move ${cardIds.length} Cards to Submission`;
  const sel = $("move-modal-select");
  sel.innerHTML = "";
  const subs = await apiJson("/api/submissions");
  const others = subs.filter((s) => s.id !== state.currentSubId);
  if (!others.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No other submissions available";
    sel.appendChild(opt);
    $("btn-confirm-move-modal").disabled = true;
  } else {
    $("btn-confirm-move-modal").disabled = false;
    for (const s of others) {
      const opt = document.createElement("option");
      opt.value = String(s.id);
      opt.textContent = `[${s.company}] ${s.title} (${s.submitted_date || "No date"})`;
      sel.appendChild(opt);
    }
  }
  $("move-card-modal").style.display = "flex";
}

function renderSubmissionCards(cardsToRender) {
  const list = $("detail-cards-list");
  list.innerHTML = "";

  if (!cardsToRender.length) {
    const q = $("sub-card-search")?.value?.trim();
    list.innerHTML = q
      ? `<div class="muted">No cards match "${escapeHtml(q)}".</div>`
      : `<div class="muted">No cards in this submission yet. Click "+ Add Card to Sub" to add your first card.</div>`;
    return;
  }

  for (const c of cardsToRender) {
    const isGraded = c.status !== "In Grading";
    const thumb = isGraded ? (c.cert_front_image || c.raw_front_image) : (c.raw_front_image || c.cert_front_image);
    let thumbHtml;
    if (thumb) {
      thumbHtml = `<img class="card-thumb" src="${resolveImgSrc(thumb)}" alt="${escapeHtml(c.card_name)}" />`;
    } else if (isGraded && c.cert_number) {
      thumbHtml = `<div class="card-thumb-empty"><strong>Graded ${escapeHtml(c.actual_grade || "")}</strong><span>Open card to pull scan</span></div>`;
    } else {
      thumbHtml = `<div class="card-thumb-empty">No Photo</div>`;
    }

    const predParts = [
      c.pred_corners != null ? `C:${c.pred_corners}` : null,
      c.pred_edges != null ? `E:${c.pred_edges}` : null,
      c.pred_centering != null ? `Ct:${c.pred_centering}` : null,
      c.pred_surface != null ? `S:${c.pred_surface}` : null,
    ].filter(Boolean);

    const linkLabel = detectLinkLabel(c.fanatics_url);

    const tile = document.createElement("div");
    tile.className = "card-row-tile";
    const isChecked = state.selectedCardIds.has(c.id);
    const cbHtml = state.bulkSelectMode
      ? `<input type="checkbox" class="card-select-cb" data-card-id="${c.id}" ${isChecked ? "checked" : ""} title="Select card" />`
      : "";
    tile.innerHTML = `
      ${cbHtml}
      <button type="button" class="card-tile-delete-btn" data-del-card-id="${c.id}" title="Delete card">🗑️</button>
      ${thumbHtml}
      <div class="card-row-info">
        <div class="card-row-title">${escapeHtml(c.card_name)}</div>
        <div class="card-row-sub">${escapeHtml(c.set_name || "")}${c.card_number && String(c.card_number).replace(/^#+/, "").trim() ? ` #${escapeHtml(String(c.card_number).replace(/^#+/, "").trim())}` : ""}</div>
        <div class="card-row-meta">
          <span class="pill">${c.status}</span>
          ${c.actual_grade ? `<span class="pill">Grade: ${escapeHtml(c.actual_grade)}</span>` : ""}
          ${c.cert_number ? `<span class="pill" style="border-color:var(--primary);color:var(--primary);font-weight:700;">Cert #${escapeHtml(c.cert_number)}</span>` : ""}
          ${c.pop_report ? `<span class="pill pill-pop" style="border-color:var(--accent);color:var(--accent);font-weight:700;">Pop ${escapeHtml(String(c.pop_report).replace(/^pop\s*/i, "").trim())}</span>` : ""}
          ${c.status === "Sold" && c.sale_source ? `<span class="pill" style="border-color:var(--green, #10b981);color:var(--green, #10b981);">${escapeHtml(c.sale_source)}</span>` : ""}
        </div>
        ${(c.status === "Sold" && c.sold_price != null) || c.market_value != null || c.raw_market_value != null ? (() => {
          const isSold = c.status === "Sold" && c.sold_price != null;
          const isGradedVal = !isSold && c.market_value != null;
          const dispVal = isSold ? c.sold_price : (isGradedVal ? c.market_value : c.raw_market_value);
          const dispLabel = isSold ? "SOLD PRICE" : (isGradedVal ? "GRADED VALUE" : "RAW VALUE");
          const dispColor = isSold ? "var(--green, #10b981)" : "var(--primary)";
          return `<div class="card-val-highlight">
            <div style="font-size:9.5px;font-weight:800;color:var(--muted);">${dispLabel}</div>
            <div style="font-size:17px;font-weight:900;color:${dispColor};">${fmtMoney(dispVal)}</div>
          </div>`;
        })() : ""}
        <div class="card-row-meta muted">
          <span>Cost: ${fmtMoney(c.total_cost)}</span>
          ${c.market_value != null && c.status !== "Sold" ? `<span style="color:var(--primary);font-weight:700;">Graded: ${fmtMoney(c.market_value)}</span>` : ""}
          ${c.raw_market_value != null && c.status !== "Sold" ? `<span style="color:var(--primary);font-weight:600;">Raw: ${fmtMoney(c.raw_market_value)}</span>` : ""}
          ${(() => {
            if (c.status === "Sold") return "";
            const refVal = c.market_value != null ? c.market_value : c.raw_market_value;
            if (refVal == null) return "";
            const estP = c.est_profit != null ? c.est_profit : (refVal - Number(c.total_cost || 0));
            return `<span class="${estP >= 0 ? "profit-pos" : "profit-neg"}" style="font-weight:700;">Est. Profit: ${fmtMoney(estP)}${c.total_cost > 0 ? ` (${estP >= 0 ? "+" : ""}${((estP / c.total_cost) * 100).toFixed(1)}% ROI)` : ""}</span>`;
          })()}
          ${predParts.length ? `<span>Pred: ${predParts.join(" ")}</span>` : ""}
          ${c.profit != null ? `<span class="${c.profit >= 0 ? "profit-pos" : "profit-neg"}">Profit: ${fmtMoney(c.profit)}${(c.total_cost + (c.selling_fees || 0)) > 0 ? ` (${c.profit >= 0 ? "+" : ""}${((c.profit / (c.total_cost + (c.selling_fees || 0))) * 100).toFixed(1)}% ROI)` : ""}${c.market_value != null && c.sold_price != null ? ` • vs Mkt: ${c.sold_price - c.market_value >= 0 ? "+" : ""}${fmtMoney(c.sold_price - c.market_value)}` : ""}</span>` : ""}
        </div>

      </div>
    `;
    const tileDelBtn = tile.querySelector(".card-tile-delete-btn");
    if (tileDelBtn) {
      tileDelBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        if (!confirm(`Delete "${c.card_name || "this card"}" from this submission?`)) return;
        try {
          await apiJson(`/api/cards/${c.id}`, { method: "DELETE" });
          showToast("Card deleted.");
          openSubmission(state.currentSubId, false, "preserve");
          loadHome(false);
        } catch (err) {
          showToast(err.message || "Could not delete card.");
        }
      });
    }
    const pullBtn = tile.querySelector(".btn-inline-pull-val");
    if (pullBtn) {
      pullBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        pullValueForCardInSub(c.id, pullBtn);
      });
    }
    const thumbEl = tile.querySelector("img.card-thumb");
    if (thumbEl) {
      const previewBox = $("thumb-hover-preview");
      const previewImg = $("thumb-hover-img");
      const positionPreview = (ev) => {
        if (!previewBox) return;
        const pad = 18;
        const boxW = previewBox.offsetWidth || 320;
        const boxH = previewBox.offsetHeight || 420;
        let left = ev.clientX + pad;
        if (left + boxW > window.innerWidth - 12) {
          left = Math.max(12, ev.clientX - boxW - pad);
        }
        let top = ev.clientY - boxH / 2;
        top = Math.max(12, Math.min(window.innerHeight - boxH - 12, top));
        previewBox.style.left = `${left}px`;
        previewBox.style.top = `${top}px`;
      };
      thumbEl.addEventListener("mouseenter", (ev) => {
        if (!previewBox || !previewImg) return;
        previewImg.src = thumbEl.src;
        previewBox.style.display = "block";
        positionPreview(ev);
      });
      thumbEl.addEventListener("mousemove", positionPreview);
      thumbEl.addEventListener("mouseleave", () => {
        if (previewBox) previewBox.style.display = "none";
      });
    }
    const cb = tile.querySelector(".card-select-cb");
    if (cb) {
      cb.addEventListener("click", (ev) => ev.stopPropagation());
      cb.addEventListener("change", (ev) => {
        if (ev.target.checked) state.selectedCardIds.add(c.id);
        else state.selectedCardIds.delete(c.id);
        updateBulkSelectionBar();
      });
    }
    const mvBtn = tile.querySelector(".btn-inline-move-card");
    if (mvBtn) {
      mvBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        openMoveCardModal([c.id]);
      });
    }
    const delCardBtn = tile.querySelector(".btn-inline-del-card");
    if (delCardBtn) {
      delCardBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        if (!confirm(`Delete "${c.card_name}"?`)) return;
        await apiJson(`/api/cards/${c.id}`, { method: "DELETE" });
        state.selectedCardIds.delete(c.id);
        showToast("Card deleted.");
        openSubmission(state.currentSubId, false, "preserve");
      });
    }
    if (isChecked) tile.classList.add("is-selected");
    tile.addEventListener("click", () => {
      if (state.bulkSelectMode) {
        const cbEl = tile.querySelector(".card-select-cb");
        if (cbEl) {
          cbEl.checked = !cbEl.checked;
          if (cbEl.checked) {
            state.selectedCardIds.add(c.id);
            tile.classList.add("is-selected");
          } else {
            state.selectedCardIds.delete(c.id);
            tile.classList.remove("is-selected");
          }
          updateBulkSelectionBar();
        }
        return;
      }
      openCardDetail(c.id);
    });
    list.appendChild(tile);
  }
}

/* ---------------- CARD DETAIL / EDIT ---------------- */
function renderPhotoSlot(imgId, emptyId, path) {
  const img = $(imgId);
  const empty = $(emptyId);
  if (path) {
    img.src = resolveImgSrc(path);
    img.style.display = "block";
    empty.style.display = "none";
  } else {
    img.src = "";
    img.style.display = "none";
    empty.style.display = "block";
  }
}

function normalizeCuratedDateStr(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  const iso = s.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  if (iso) {
    return `${iso[1]}-${iso[2].padStart(2, "0")}-${iso[3].padStart(2, "0")}`;
  }
  const mdy = s.match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})$/);
  if (mdy) {
    const yr = mdy[3].length === 2 ? `20${mdy[3]}` : mdy[3];
    return `${yr}-${mdy[1].padStart(2, "0")}-${mdy[2].padStart(2, "0")}`;
  }
  const compact = s.match(/^(\d{4})(\d{2})(\d{2})$/);
  if (compact) {
    return `${compact[1]}-${compact[2]}-${compact[3]}`;
  }
  const parsed = new Date(s);
  if (!Number.isNaN(parsed.getTime())) {
    const y = parsed.getFullYear();
    const m = String(parsed.getMonth() + 1).padStart(2, "0");
    const d = String(parsed.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }
  return s;
}

function setActualSubgradesUI(raw) {
  const s = String(raw || "").trim();
  if ($("edit-actual-subgrades")) $("edit-actual-subgrades").value = s;
  const pick = (pat) => {
    const m = s.match(pat);
    return m ? m[1] : "";
  };
  if ($("edit-actual-corners")) $("edit-actual-corners").value = pick(/(?:\bC|Corners)\s*[:=]\s*(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b/i);
  if ($("edit-actual-edges")) $("edit-actual-edges").value = pick(/(?:\bE|Edges)\s*[:=]\s*(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b/i);
  if ($("edit-actual-centering")) $("edit-actual-centering").value = pick(/(?:\bCt|Centering|Center)\s*[:=]\s*(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b/i);
  if ($("edit-actual-surface")) $("edit-actual-surface").value = pick(/(?:\bS|Surface)\s*[:=]\s*(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b/i);
}

function syncActualSubgradesHidden() {
  const parts = [];
  const c = ($("edit-actual-corners")?.value || "").trim();
  const e = ($("edit-actual-edges")?.value || "").trim();
  const ct = ($("edit-actual-centering")?.value || "").trim();
  const s = ($("edit-actual-surface")?.value || "").trim();
  if (c) parts.push(`C:${c}`);
  if (e) parts.push(`E:${e}`);
  if (ct) parts.push(`Ct:${ct}`);
  if (s) parts.push(`S:${s}`);
  if ($("edit-actual-subgrades")) $("edit-actual-subgrades").value = parts.join(" ");
}

function setCardStatusValue(val) {
  const v = val || "In Grading";
  if ($("edit-status")) $("edit-status").value = v;
  document.querySelectorAll("#card-status-pills .status-pill-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.status === v);
  });
}

function updateComputedCardMetrics() {
  const acq = Number($("edit-acq-cost").value || 0);
  const grd = Number($("edit-grade-cost").value || 0);
  const shp = Number($("edit-ship-cost").value || 0);
  const fees = Number($("edit-selling-fees").value || 0);
  const soldRaw = $("edit-sold-price").value;
  const initRaw = $("edit-initial-graded-value").value;
  const rawValInput = $("edit-raw-market-value")?.value ?? "";
  const totalCost = acq + grd + shp;
  $("edit-total-cost-display").textContent = `Total Cost: ${fmtMoney(totalCost)}`;

  const mktRaw = $("edit-market-value").value;
  const heroValEl = $("card-hero-value-display");
  const heroKickerEl = $("card-hero-value-kicker");
  const hasGrade = Boolean(($("edit-actual-grade")?.value || "").trim());
  if (heroKickerEl) {
    heroKickerEl.textContent = hasGrade ? "CURRENT GRADED VALUE" : "CURRENT UNGRADED / EST. VALUE";
  }
  const hasRawVal = rawValInput !== "" && !Number.isNaN(Number(rawValInput));
  if (heroValEl) {
    const activeVal = (mktRaw !== "" && !Number.isNaN(Number(mktRaw)))
      ? Number(mktRaw)
      : (hasRawVal
        ? Number(rawValInput)
        : (initRaw !== "" && !Number.isNaN(Number(initRaw)) ? Number(initRaw) : null));
    heroValEl.textContent = activeVal !== null ? fmtMoney(activeVal) : "—";
  }

  const rawLineEl = $("card-hero-raw-line");
  const rawDispEl = $("card-hero-raw-display");
  if (rawLineEl && rawDispEl) {
    if (hasRawVal) {
      rawDispEl.textContent = fmtMoney(Number(rawValInput));
      rawLineEl.style.display = "block";
    } else {
      rawLineEl.style.display = "none";
    }
  }

  const unrealEl = $("edit-unrealized-display");
  const hasMkt = mktRaw !== "" && !Number.isNaN(Number(mktRaw));
  const hasInit = initRaw !== "" && !Number.isNaN(Number(initRaw));
  if (hasMkt || hasRawVal || hasInit) {
    const refVal = hasMkt ? Number(mktRaw) : (hasRawVal ? Number(rawValInput) : Number(initRaw));
    const gain = refVal - totalCost;
    const roiStr = totalCost > 0 ? ` • ${gain >= 0 ? "+" : ""}${((gain / totalCost) * 100).toFixed(1)}% ROI` : "";
    unrealEl.textContent = `${fmtMoney(gain)}${roiStr}`;
    unrealEl.className = `computed-box compact-computed ${gain >= 0 ? "profit-pos" : "profit-neg"}`;
  } else {
    unrealEl.textContent = "—";
    unrealEl.className = "computed-box compact-computed";
  }

  const profitEl = $("edit-profit-display");
  const heroNetEl = $("card-hero-net-profit-display");
  if (soldRaw !== "" && !Number.isNaN(Number(soldRaw))) {
    const soldNum = Number(soldRaw);
    const profit = soldNum - totalCost - fees;
    const costWithFees = totalCost + fees;
    const roiStr = costWithFees > 0 ? `${profit >= 0 ? "+" : ""}${((profit / costWithFees) * 100).toFixed(1)}% ROI` : "";
    const vsMkt = hasMkt ? `${roiStr ? " • " : ""}vs Mkt: ${soldNum - Number(mktRaw) >= 0 ? "+" : ""}${fmtMoney(soldNum - Number(mktRaw))}` : "";
    if (heroNetEl) {
      heroNetEl.textContent = fmtMoney(profit);
      heroNetEl.style.color = profit >= 0 ? "var(--accent-2, #10b981)" : "#ef4444";
    }
    profitEl.textContent = `${roiStr}${vsMkt}` || "Sold";
    profitEl.className = `computed-box compact-computed ${profit >= 0 ? "profit-pos" : "profit-neg"}`;
  } else {
    if (heroNetEl) {
      heroNetEl.textContent = "—";
      heroNetEl.style.color = "";
    }
    profitEl.textContent = "Unsold";
    profitEl.className = "computed-box compact-computed";
  }
}

function autoPromoteStatusIfGraded() {
  if ($("edit-status").value === "In Grading") {
    const hasLink = $("edit-fanatics-url").value.trim().length > 0;
    const hasCert = $("edit-cert-number").value.trim().length > 0;
    const hasGrade = $("edit-actual-grade").value.trim().length > 0;
    if (hasLink || hasCert || hasGrade) {
      setCardStatusValue("Unsold");
    }
  }
}

function extractDraggedImageUrl(dt) {
  if (!dt) return "";
  const html = dt.getData("text/html") || "";
  if (html) {
    const m = html.match(/<img[^>]+src=["']([^"']+)["']/i);
    if (m && m[1]) return m[1].replace(/&amp;/g, "&");
  }
  const uriList = dt.getData("text/uri-list") || "";
  if (uriList) {
    const first = uriList.split(/\r?\n/).find((ln) => ln.trim() && !ln.trim().startsWith("#"));
    if (first) return first.trim();
  }
  const plain = (dt.getData("text/plain") || "").trim();
  if (plain.startsWith("http://") || plain.startsWith("https://") || plain.startsWith("data:image/")) {
    return plain;
  }
  return "";
}

async function uploadDroppedImageUrl(side, imageUrl) {
  if (!state.currentCardId || !imageUrl) return;
  showToast("Downloading dragged image...");
  try {
    const res = await apiJson(`/api/cards/${state.currentCardId}/upload-scan-url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ side, image_url: imageUrl }),
    });
    if (res.card) {
      state.currentCardData = res.card;
      renderAllCardPhotos(res.card);
      showToast(`Saved ${side.replace("_", " ")} image!`);
    }
  } catch (err) {
    showToast(err.message);
  }
}

async function pullAllDataFromLink(url) {
  const clean = (url || "").trim();
  if (!clean || (!clean.startsWith("http://") && !clean.startsWith("https://")) || !state.currentCardId) {
    showToast("Enter a valid graded card URL first.");
    return;
  }
  $("cert-fetch-status").textContent = "Pulling card data & cert scans from link...";
  try {
    captureCardFormSnapshot();
    $("btn-undo-autofill").style.display = "inline-flex";
    const res = await apiJson(`/api/cards/${state.currentCardId}/pull-from-link`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: clean,
        win_x: Math.round(window.screenX || 0),
        win_y: Math.round(window.screenY || 0),
        win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
        win_h: Math.round(window.outerHeight || window.innerHeight || 800),
      }),
    });
    $("cert-fetch-status").textContent = res.message || "Link checked.";
    if (res.card) {
      state.currentCardData = res.card;
      renderAllCardPhotos(res.card);
      if (res.card.card_name) $("edit-card-name").value = res.card.card_name;
      if (res.card.card_year) $("edit-card-year").value = res.card.card_year;
      if (res.card.set_name) $("edit-set-name").value = res.card.set_name;
      if (res.card.card_number) $("edit-card-number").value = res.card.card_number;
      if (res.card.cert_number) $("edit-cert-number").value = res.card.cert_number;
      if ($("edit-pop-report") && res.card.pop_report !== undefined) $("edit-pop-report").value = String(res.card.pop_report || "").replace(/^pop\s*/i, "").trim();
      if (res.card.actual_grade) $("edit-actual-grade").value = res.card.actual_grade;
      if ($("edit-pop-report") && res.card.pop_report !== undefined) $("edit-pop-report").value = String(res.card.pop_report || "").replace(/^pop\s*/i, "").trim();
      if (res.card.status) $("edit-status").value = res.card.status;
      if (res.card.cert_lookup_url) {
        const certLink = $("link-official-cert");
        certLink.href = res.card.cert_lookup_url;
        certLink.style.display = "inline-flex";
      }
      updateComputedCardMetrics();
    }
    showToast(res.success ? "Card data pulled from link!" : "Link saved.");
  } catch (err) {
    $("cert-fetch-status").textContent = err.message;
    showToast(err.message);
  }
}

async function autoExtractFromGradedLink(url, isWizard = false) {
  const clean = (url || "").trim();
  if (!clean || (!clean.startsWith("http://") && !clean.startsWith("https://"))) return;
  try {
    const res = await apiJson("/api/extract-link-info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: clean, company: isWizard ? ($("sub-company")?.value || "") : (state.currentCardData?.submission_company || "") }),
    });
    if (!res) return;
    if (isWizard) {
      if (res.cert_number && !$("wiz-cert-num").value.trim()) $("wiz-cert-num").value = res.cert_number;
      if (res.card_year && !$("wiz-card-year").value.trim()) $("wiz-card-year").value = res.card_year;
      if (res.set_name && !$("wiz-set-name").value.trim()) $("wiz-set-name").value = res.set_name;
      if (res.card_number && !$("wiz-card-number").value.trim()) $("wiz-card-number").value = res.card_number;
      if (res.cert_number) showToast(`Extracted Cert #${res.cert_number} from link!`);
      return;
    }

    let changed = false;
    if (res.cert_number || res.actual_grade || res.card_year || res.set_name || res.card_number || res.card_name) {
      captureCardFormSnapshot();
      $("btn-undo-autofill").style.display = "inline-flex";
    }
    if (res.cert_number && !$("edit-cert-number").value.trim()) {
      $("edit-cert-number").value = res.cert_number;
      changed = true;
    }
    if (res.actual_grade && !$("edit-actual-grade").value.trim()) {
      $("edit-actual-grade").value = res.actual_grade;
      changed = true;
    }
    if (res.card_year && !$("edit-card-year").value.trim()) {
      $("edit-card-year").value = res.card_year;
      changed = true;
    }
    if (res.set_name && !$("edit-set-name").value.trim()) {
      $("edit-set-name").value = res.set_name;
      changed = true;
    }
    if (res.card_number && !$("edit-card-number").value.trim()) {
      $("edit-card-number").value = res.card_number;
      changed = true;
    }
    if (res.card_name && !$("edit-card-name").value.trim()) {
      $("edit-card-name").value = res.card_name;
      changed = true;
    }
    if (changed) {
      autoPromoteStatusIfGraded();
      const certVal = $("edit-cert-number").value.trim();
      if (certVal) {
        $("cert-fetch-status").textContent = `Extracted Cert #${certVal} from link. Click "Pull Cert Scans" to fetch slab photos & official metadata.`;
        showToast(`Extracted Cert #${certVal} from link!`);
      } else {
        showToast("Extracted card details from link!");
      }
    }
  } catch {
    // Silent fallback if site blocks automated fetch
  }
}

const CARD_SIDE_LABELS = {
  cert_front: "Cert Front",
  cert_back: "Cert Back",
  raw_front: "Raw Front",
  raw_back: "Raw Back",
};

function selectMainCardPhoto(side) {
  const c = state.currentCardData;
  if (!side) side = "cert_front";
  state.selectedCardPhotoSide = side;

  document.querySelectorAll(".card-thumb-strip .photo-slot").forEach((el) => {
    el.classList.toggle("active-thumb", el.dataset.side === side);
  });

  const labelEl = $("card-main-stage-label");
  if (labelEl) labelEl.textContent = CARD_SIDE_LABELS[side] || "Card Photo";

  const path = c ? getCardImageBySide(c, side) : "";
  const img = $("card-main-stage-img");
  const empty = $("card-main-stage-empty");
  if (img && empty) {
    if (path) {
      img.src = resolveImgSrc(path);
      img.style.display = "block";
      empty.style.display = "none";
    } else {
      img.src = "";
      img.style.display = "none";
      empty.style.display = "block";
    }
  }

  const acts = $("card-main-stage-actions");
  if (acts) {
    const isLocal = Boolean(path && !path.startsWith("http://") && !path.startsWith("https://"));
    acts.classList.toggle("visible", Boolean(path));
    if ($("btn-main-open-file")) $("btn-main-open-file").style.display = isLocal ? "inline-flex" : "none";
    if ($("btn-main-open-folder")) $("btn-main-open-folder").style.display = isLocal ? "inline-flex" : "none";
    if ($("btn-main-lightbox")) $("btn-main-lightbox").style.display = path ? "inline-flex" : "none";
  }
}

function renderAllCardPhotos(c) {
  renderPhotoSlot("img-raw-front", "empty-raw-front", c.raw_front_image);
  renderPhotoSlot("img-raw-back", "empty-raw-back", c.raw_back_image);
  renderPhotoSlot("img-cert-front", "empty-cert-front", c.cert_front_image);
  renderPhotoSlot("img-cert-back", "empty-cert-back", c.cert_back_image);

  const slotMap = {
    "actions-raw-front": c.raw_front_image,
    "actions-raw-back": c.raw_back_image,
    "actions-cert-front": c.cert_front_image,
    "actions-cert-back": c.cert_back_image,
  };
  Object.entries(slotMap).forEach(([id, path]) => {
    const el = $(id);
    if (!el) return;
    const isLocal = Boolean(path && !path.startsWith("http://") && !path.startsWith("https://"));
    el.classList.toggle("visible", isLocal);
  });

  const swapBtn = $("btn-swap-raw");
  if (swapBtn) {
    swapBtn.style.display = (c.raw_front_image || c.raw_back_image) ? "inline-flex" : "none";
  }

  // Pick best default side if current selection has no image
  let side = state.selectedCardPhotoSide;
  if (!side || !getCardImageBySide(c, side)) {
    side = c.cert_front_image ? "cert_front"
      : c.raw_front_image ? "raw_front"
      : c.cert_back_image ? "cert_back"
      : c.raw_back_image ? "raw_back"
      : "cert_front";
  }
  selectMainCardPhoto(side);
}

async function openLocalPath(relPath, mode = "folder") {
  if (!relPath || relPath.startsWith("http://") || relPath.startsWith("https://")) {
    showToast("Only locally saved files can be opened in your file explorer.");
    return;
  }
  try {
    await apiJson("/api/open-local-path", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: relPath, mode }),
    });
  } catch (err) {
    showToast(err.message);
  }
}

function getCardImageBySide(c, side) {
  if (!c) return "";
  if (side === "raw_front") return c.raw_front_image || "";
  if (side === "raw_back") return c.raw_back_image || "";
  if (side === "cert_front") return c.cert_front_image || "";
  if (side === "cert_back") return c.cert_back_image || "";
  return "";
}

async function uploadRawPair(fileA, fileB) {
  if (!state.currentCardId || !fileA || !fileB) return;
  const fd = new FormData();
  fd.append("files", fileA, fileA.name || "img1.png");
  fd.append("files", fileB, fileB.name || "img2.png");
  const res = await apiJson(`/api/cards/${state.currentCardId}/upload-raw-pair`, {
    method: "POST",
    body: fd,
  });
  if (res.card) {
    state.currentCardData = res.card;
    renderAllCardPhotos(res.card);
    showToast(`Auto-sorted! Front: ${res.front_filename} • Back: ${res.back_filename}`);
  }
}

async function classifyAndAssignWizardRawPair(fileA, fileB) {
  if (!fileA || !fileB) return;
  const fd = new FormData();
  fd.append("files", fileA, fileA.name || "img1.png");
  fd.append("files", fileB, fileB.name || "img2.png");
  try {
    const res = await apiJson("/api/classify-raw-pair", { method: "POST", body: fd });
    const files = [fileA, fileB];
    const frontFile = files[res.front_index];
    const backFile = files[res.back_index];

    const dtFront = new DataTransfer();
    dtFront.items.add(frontFile);
    $("wiz-raw-front").files = dtFront.files;

    const dtBack = new DataTransfer();
    dtBack.items.add(backFile);
    $("wiz-raw-back").files = dtBack.files;

    const renderPrev = (file, prevId) => {
      const box = $(prevId);
      const reader = new FileReader();
      reader.onload = (ev) => {
        box.innerHTML = `<img src="${ev.target.result}" alt="Preview" />`;
      };
      reader.readAsDataURL(file);
    };
    renderPrev(frontFile, "wiz-preview-front");
    renderPrev(backFile, "wiz-preview-back");
    showToast(`Auto-sorted! Front: ${frontFile.name} • Back: ${backFile.name}`);
  } catch (err) {
    showToast(err.message);
  }
}

async function populateMoveSubmissionDropdown(currentSubId) {
  const sel = $("move-card-sub-select");
  if (!sel) return;
  try {
    const subs = await apiJson("/api/submissions");
    sel.innerHTML = "";
    const others = subs.filter((s) => s.id !== currentSubId);
    if (!others.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "No other subs";
      sel.appendChild(opt);
      $("btn-move-card").disabled = true;
      return;
    }
    $("btn-move-card").disabled = false;
    const ph = document.createElement("option");
    ph.value = "";
    ph.textContent = "Move to submission...";
    sel.appendChild(ph);
    for (const s of others) {
      const opt = document.createElement("option");
      opt.value = String(s.id);
      opt.textContent = `[${s.company}] ${s.title} (${s.submitted_date || "No date"})`;
      sel.appendChild(opt);
    }
  } catch {
    // ignore
  }
}

function captureCardFormSnapshot() {
  state.lastCardSnapshot = {
    card_name: $("edit-card-name").value,
    card_year: $("edit-card-year").value,
    language: $("edit-card-language")?.value || "",
    set_name: $("edit-set-name").value,
    card_number: $("edit-card-number").value,
    actual_grade: $("edit-actual-grade").value,
    market_value: $("edit-market-value").value,
    status: $("edit-status").value,
  };
}

async function pullCertScansForCurrentCard(certNum, silent = false) {
  if (!certNum) return;
  if (!silent) $("cert-fetch-status").textContent = "Fetching cert scans from grading company...";
  try {
    const res = await apiJson(`/api/cards/${state.currentCardId}/fetch-cert`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        cert_number: certNum,
        fanatics_url: ($("edit-fanatics-url")?.value || "").trim(),
        win_x: Math.round(window.screenX || 0),
        win_y: Math.round(window.screenY || 0),
        win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
        win_h: Math.round(window.outerHeight || window.innerHeight || 800),
      }),
    });
    $("cert-fetch-status").textContent = res.message;
    if (res.card) {
      captureCardFormSnapshot();
      $("btn-undo-autofill").style.display = "inline-flex";
      state.currentCardData = res.card;
      renderAllCardPhotos(res.card);
      if (res.card.card_name) $("edit-card-name").value = res.card.card_name;
      if (res.card.card_year) $("edit-card-year").value = res.card.card_year;
      if (res.card.set_name) $("edit-set-name").value = res.card.set_name;
      if (res.card.card_number) $("edit-card-number").value = res.card.card_number;
      if (res.card.actual_grade) $("edit-actual-grade").value = res.card.actual_grade;
      if (res.card.actual_subgrades) setActualSubgradesUI(res.card.actual_subgrades);
      if (res.card.market_value != null) setCostInputValue($("edit-market-value"), res.card.market_value);
      if (res.card.raw_market_value != null && $("edit-raw-market-value")) setCostInputValue($("edit-raw-market-value"), res.card.raw_market_value);
      setCardStatusValue(res.card.status);
      updateComputedCardMetrics();
    }
    if (res.lookup_url) {
      const link = $("link-official-cert");
      link.href = res.lookup_url;
      link.style.display = "inline-flex";
    }
    if (!silent || res.success) {
      showToast(res.success ? "Cert scans pulled!" : "Official cert link ready.");
    }
  } catch (err) {
    $("cert-fetch-status").textContent = err.message;
  }
}

async function openCardDetail(cardId, pushHistory = true) {
  state.currentCardId = cardId;
  state.cardFormDirty = false;
  const c = await apiJson(`/api/cards/${cardId}`);
  state.currentCardData = c;
  state.currentSubId = c.submission_id;
  switchView("view-card", { view: "card", cardId, subId: c.submission_id, hash: `#card/${cardId}` }, pushHistory);

  $("card-detail-heading").textContent = `${c.card_name} (${c.submission_company} • ${c.submission_title})`;
  if ($("card-detail-sub-pill")) $("card-detail-sub-pill").textContent = `${c.submission_company} • ${c.submission_title}`;
  state.selectedCardPhotoSide = null;
  renderAllCardPhotos(c);

  $("edit-cert-number").value = c.cert_number || "";
  if ($("edit-pop-report")) $("edit-pop-report").value = String(c.pop_report || "").replace(/^pop\s*/i, "").trim();
  const certLink = $("link-official-cert");
  if (c.cert_lookup_url) {
    certLink.href = c.cert_lookup_url;
    certLink.style.display = "inline-flex";
  } else {
    certLink.style.display = "none";
  }
  const psaZipLnk = $("link-psa-zip");
  if (psaZipLnk) {
    if (c.psa_images_zip_url) {
      psaZipLnk.href = c.psa_images_zip_url;
      psaZipLnk.style.display = "inline-flex";
    } else {
      psaZipLnk.style.display = "none";
    }
  }
  $("cert-fetch-status").textContent = "";
  if ($("market-fetch-status")) $("market-fetch-status").textContent = c.market_value_source ? `Source: ${c.market_value_source}` : "";
  populateMoveSubmissionDropdown(c.submission_id);
  state.lastCardSnapshot = null;
  $("btn-undo-autofill").style.display = "none";

  $("edit-card-name").value = c.card_name || "";
  $("edit-set-name").value = c.set_name || "";
  $("edit-card-year").value = c.card_year || "";
  if ($("edit-card-language")) $("edit-card-language").value = c.language || "";
  $("edit-card-number").value = String(c.card_number || "").replace(/^#+/, "");
  setCardStatusValue(c.status || "In Grading");
  setCostInputValue($("edit-acq-cost"), c.acquisition_cost);
  setCostInputValue($("edit-grade-cost"), c.grading_cost);
  setCostInputValue($("edit-ship-cost"), c.shipping_cost);
  if ($("edit-pred-overall")) $("edit-pred-overall").value = c.pred_overall || "";
  $("edit-pred-corners").value = c.pred_corners ?? "";
  $("edit-pred-edges").value = c.pred_edges ?? "";
  $("edit-pred-centering").value = c.pred_centering ?? "";
  $("edit-pred-surface").value = c.pred_surface ?? "";
  $("edit-actual-grade").value = c.actual_grade || "";
  setActualSubgradesUI(c.actual_subgrades || "");
  if ($("edit-curated-date")) $("edit-curated-date").value = c.curated_date || "";
  if ($("edit-pc-url")) $("edit-pc-url").value = c.pricecharting_url || "";
  if ($("link-pc-url")) {
    const pcVal = (c.pricecharting_url || "").trim();
    if (pcVal.startsWith("http://") || pcVal.startsWith("https://")) {
      $("link-pc-url").href = pcVal;
      $("link-pc-url").textContent = pcVal.toLowerCase().includes("tcgplayer") ? "TCGplayer ↗" : "PriceCharting ↗";
      $("link-pc-url").style.display = "inline-flex";
    } else {
      $("link-pc-url").style.display = "none";
    }
  }
  setCostInputValue($("edit-initial-graded-value"), c.initial_graded_value);
  setCostInputValue($("edit-market-value"), c.market_value);
  if ($("edit-raw-market-value")) setCostInputValue($("edit-raw-market-value"), c.raw_market_value);
  $("edit-fanatics-url").value = c.fanatics_url || "";
  setCostInputValue($("edit-sold-price"), c.sold_price);
  setCostInputValue($("edit-selling-fees"), c.selling_fees);
  $("edit-sold-date").value = c.sold_date || "";
  if ($("edit-sale-source")) $("edit-sale-source").value = c.sale_source || "";
  $("edit-notes").value = c.notes || "";



  const fanaticsLink = $("link-fanatics");
  if (c.fanatics_url) {
    fanaticsLink.href = c.fanatics_url;
    fanaticsLink.textContent = detectLinkLabel(c.fanatics_url);
    fanaticsLink.style.display = "inline-flex";
  } else {
    fanaticsLink.style.display = "none";
  }

  updateComputedCardMetrics();

  // Cert scans are pulled only when clicking Pull Cert Scans manually.
}

/* ---------------- 3D SPIN / FLIP & ZOOM LIGHTBOX ---------------- */
function getCurrentLightboxPath() {
  const c = state.currentCardData;
  if (!c) return "";
  const side = state.lightboxFlipped ? "back" : "front";
  return state.lightboxGroup === "cert"
    ? (side === "front" ? c.cert_front_image : c.cert_back_image)
    : (side === "front" ? c.raw_front_image : c.raw_back_image);
}

function applyLightboxZoomTransform() {
  const frontImg = $("lightbox-front-img");
  const backImg = $("lightbox-back-img");
  const activeImg = state.lightboxFlipped ? backImg : frontImg;
  const otherImg = state.lightboxFlipped ? frontImg : backImg;
  if (otherImg) otherImg.style.transform = "translate(0px, 0px) scale(1)";
  if (activeImg) {
    activeImg.style.transform = `translate(${state.lightboxPanX}px, ${state.lightboxPanY}px) scale(${state.lightboxZoom})`;
  }
  const scene = $("card-3d-scene");
  if (scene) {
    scene.style.cursor = state.lightboxZoom > 1 ? (state.isPanning ? "grabbing" : "grab") : "pointer";
  }
  if ($("btn-zoom-reset")) {
    $("btn-zoom-reset").textContent = `${Math.round(state.lightboxZoom * 100)}%`;
  }
}

function resetLightboxZoom() {
  state.lightboxZoom = 1;
  state.lightboxPanX = 0;
  state.lightboxPanY = 0;
  state.isPanning = false;
  applyLightboxZoomTransform();
}

function setLightboxZoom(newZoom) {
  const clamped = Math.min(3.5, Math.max(1, Number(newZoom.toFixed(2))));
  state.lightboxZoom = clamped;
  if (clamped === 1) {
    state.lightboxPanX = 0;
    state.lightboxPanY = 0;
  }
  applyLightboxZoomTransform();
}

function updateLightboxLocalButtons() {
  const p = getCurrentLightboxPath();
  const isLocal = Boolean(p && !p.startsWith("http://") && !p.startsWith("https://"));
  if ($("btn-lightbox-open-file")) $("btn-lightbox-open-file").style.display = isLocal ? "inline-flex" : "none";
  if ($("btn-lightbox-open-folder")) $("btn-lightbox-open-folder").style.display = isLocal ? "inline-flex" : "none";
}

function openCardSpinLightbox(group, startSide) {
  const c = state.currentCardData;
  if (!c) return;
  state.lightboxGroup = group;
  const frontPath = group === "cert" ? c.cert_front_image : c.raw_front_image;
  const backPath = group === "cert" ? c.cert_back_image : c.raw_back_image;

  const frontImg = $("lightbox-front-img");
  const backImg = $("lightbox-back-img");
  const frontMiss = $("lightbox-front-missing");
  const backMiss = $("lightbox-back-missing");

  if (frontPath) {
    frontImg.src = resolveImgSrc(frontPath);
    frontImg.style.display = "block";
    frontMiss.style.display = "none";
  } else {
    frontImg.style.display = "none";
    frontMiss.style.display = "block";
  }

  if (backPath) {
    backImg.src = resolveImgSrc(backPath);
    backImg.style.display = "block";
    backMiss.style.display = "none";
  } else {
    backImg.style.display = "none";
    backMiss.style.display = "block";
  }

  state.lightboxFlipped = startSide === "back";
  resetLightboxZoom();
  updateLightboxFlipUI(group === "cert" ? "Cert Scan" : "Raw Photo");
  updateLightboxLocalButtons();
  $("lightbox").style.display = "flex";
}

function updateLightboxFlipUI(prefix = "Card") {
  const inner = $("card-3d-inner");
  if (state.lightboxFlipped) {
    inner.classList.add("is-flipped");
    $("lightbox-side-label").textContent = `${prefix} • Back`;
  } else {
    inner.classList.remove("is-flipped");
    $("lightbox-side-label").textContent = `${prefix} • Front`;
  }
}

function toggleLightboxSpin() {
  state.lightboxFlipped = !state.lightboxFlipped;
  resetLightboxZoom();
  const currentPrefix = $("lightbox-side-label").textContent.split(" • ")[0] || "Card";
  updateLightboxFlipUI(currentPrefix);
  updateLightboxLocalButtons();
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function uploadDroppedCardScan(side, file) {
  if (!state.currentCardId || !file) return;
  const fd = new FormData();
  fd.append("side", side);
  fd.append("file", file, file.name || `${side}.png`);
  const res = await apiJson(`/api/cards/${state.currentCardId}/upload-scan`, { method: "POST", body: fd });
  if (res.card) {
    state.currentCardData = res.card;
    renderAllCardPhotos(res.card);
    showToast(`Uploaded ${side.replace("_", " ")} photo!`);
  }
}

/* ---------------- EVENT WIRING ---------------- */
async function runBatchWithModal({ title, items, cancelLabel = "✕ Cancel", batchSize = 5, workerFn, onCancel }) {
  const modal = $("import-progress-modal");
  const titleEl = $("imp-modal-title");
  const statusEl = $("imp-modal-status");
  const barEl = $("imp-modal-bar");
  const pctEl = $("imp-modal-pct");
  const cancelBtn = $("btn-cancel-import-modal");

  let cancelled = false;
  const controller = new AbortController();
  if (titleEl) titleEl.textContent = title || "Processing...";
  if (statusEl) statusEl.textContent = `Starting (${items.length} item${items.length === 1 ? "" : "s"})...`;
  if (barEl) barEl.style.width = "0%";
  if (pctEl) pctEl.textContent = "0%";
  if (cancelBtn) {
    cancelBtn.disabled = false;
    cancelBtn.textContent = cancelLabel;
    cancelBtn.onclick = async () => {
      cancelled = true;
      cancelBtn.disabled = true;
      if (statusEl) statusEl.textContent = "Stopping...";
      controller.abort();
      if (onCancel) await onCancel();
    };
  }
  if (modal) modal.style.display = "block";

  let done = 0;
  let successCount = 0;
  const BATCH = Math.max(1, batchSize || 5);
  try {
    for (let i = 0; i < items.length; i += BATCH) {
      if (cancelled) break;
      const chunk = items.slice(i, i + BATCH);
      await Promise.all(chunk.map(async (item) => {
        if (cancelled) return;
        const ok = await workerFn(item, controller.signal);
        if (cancelled && !ok) return;
        if (ok) successCount++;
        done++;
        if (!cancelled) {
          const pct = Math.round((done / Math.max(1, items.length)) * 100);
          if (statusEl) statusEl.textContent = `Processed ${done} of ${items.length}...`;
          if (barEl) barEl.style.width = `${pct}%`;
          if (pctEl) pctEl.textContent = `${pct}%`;
        }
      }));
    }
  } finally {
    if (modal) modal.style.display = "none";
    if (cancelBtn) cancelBtn.onclick = null;
  }
  return { cancelled, done, successCount };
}

function askKeepOrDeleteOnStop({ title, message, keepLabel = "✅ Keep Completed Data", deleteLabel = "🗑️ Delete Completed Data" }) {
  return new Promise((resolve) => {
    const modal = $("stop-batch-choice-modal");
    const tEl = $("stop-batch-title");
    const mEl = $("stop-batch-msg");
    const keepBtn = $("btn-stop-batch-keep");
    const delBtn = $("btn-stop-batch-delete");
    if (!modal || !keepBtn || !delBtn) {
      resolve(confirm(`${message}\n\nClick OK to KEEP completed data, or Cancel to DELETE it.`) ? "keep" : "delete");
      return;
    }
    if (tEl) tEl.textContent = title || "⏹️ Process Stopped";
    if (mEl) mEl.textContent = message || "Do you want to keep what has completed so far, or delete the processed data?";
    keepBtn.textContent = keepLabel;
    delBtn.textContent = deleteLabel;
    const cleanup = (choice) => {
      modal.style.display = "none";
      keepBtn.onclick = null;
      delBtn.onclick = null;
      resolve(choice);
    };
    keepBtn.onclick = () => cleanup("keep");
    delBtn.onclick = () => cleanup("delete");
    modal.style.display = "flex";
  });
}


function downloadCleanEbayBookkeepingCsv(items) {
  if (!items || !items.length) return;
  const hdr = ["Sale Date", "Order Number", "Item Number", "Item Title", "Qty", "Sold For", "Shipping Collected", "eBay Tax Collected"];
  const rows = items.map((x) => [
    x.sale_date, x.order_number, x.item_number, `"${(x.item_title || "").replace(/"/g, '""')}"`,
    x.quantity, Number(x.sold_for || 0).toFixed(2), Number(x.shipping_collected || 0).toFixed(2), Number(x.ebay_tax || 0).toFixed(2),
  ].join(","));
  const blob = new Blob([[hdr.join(","), ...rows].join("\n")], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `ebay_bookkeeping_clean_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
}

function openEbayReviewModal(res, onApplied) {
  const modal = $("ebay-modal");
  const bodyEl = $("ebay-import-summary");
  const footerEl = $("ebay-modal-footer");
  const dlBtn = $("btn-download-ebay-bookkeeping");
  const confirmBtn = $("btn-confirm-ebay-apply");
  const cancelBtn = $("btn-cancel-ebay-apply");
  const closeBtn = $("btn-close-ebay");
  const unmatchedCb = $("ebay-create-unmatched-cb");
  const unmatchedLabel = $("ebay-create-unmatched-label");
  const subTitleInput = $("ebay-sub-title-input");
  if (!modal || !bodyEl) return;

  const matched = res.matched || [];
  const unmatched = res.unmatched || [];
  const items = res.items || [];
  const multiCount = matched.filter((m) => (m.candidates || []).length > 1).length;

  if (dlBtn) {
    dlBtn.style.display = items.length ? "inline-flex" : "none";
    dlBtn.onclick = () => downloadCleanEbayBookkeepingCsv(items);
  }
  if (subTitleInput) subTitleInput.value = "";

  const closeEbayModal = () => {
    modal.style.display = "none";
  };
  if (closeBtn) closeBtn.onclick = closeEbayModal;
  if (cancelBtn) cancelBtn.onclick = closeEbayModal;

  const updateFooterSummary = () => {
    const checkedCount = bodyEl.querySelectorAll(".ebay-match-cb:checked").length;
    const uncheckedCount = matched.length - checkedCount;
    const newSubCount = unmatched.length + uncheckedCount;
    if (confirmBtn) {
      confirmBtn.disabled = false;
      confirmBtn.textContent = checkedCount > 0
        ? `✅ Confirm & Mark ${checkedCount} Sold`
        : "✅ Confirm & Apply Updates";
    }
    if (unmatchedLabel) {
      unmatchedLabel.textContent = `Create an "eBay Sales" submission with ${newSubCount} unmatched / unchecked item(s) for ROI & bookkeeping`;
    }
    if (unmatchedCb) {
      unmatchedCb.closest("label").style.display = newSubCount > 0 ? "flex" : "none";
    }
  };

  const renderThumbHtml = (imgUrl, cardName) => {
    const resolved = resolveImgSrc(imgUrl);
    if (resolved) {
      return `<img src="${escapeHtml(resolved)}" alt="${escapeHtml(cardName)}" loading="lazy" onerror="this.outerHTML='<div class=\'ebay-thumb-empty\'>No Scan</div>'" />`;
    }
    return `<div class="ebay-thumb-empty">No Scan</div>`;
  };

  const renderProfitHtml = (soldFor, totalCost) => {
    const cost = Number(totalCost || 0);
    const sold = Number(soldFor || 0);
    if (cost <= 0) {
      return `<span class="muted" style="font-size:12px;">Card Cost: $0.00</span>`;
    }
    const profit = sold - cost;
    const roi = (profit / cost) * 100;
    const color = profit >= 0 ? "var(--gem)" : "var(--danger, #ff5c7a)";
    const sign = profit >= 0 ? "+" : "";
    return `<span style="font-size:12.5px;font-weight:700;color:${color};">Cost ${fmtMoney(cost)} → Profit ${sign}${fmtMoney(profit)} (${sign}${roi.toFixed(0)}% ROI)</span>`;
  };

  const matchRowsHtml = matched.length
    ? matched.map((m, idx) => {
        const cands = m.candidates || [];
        const hasMulti = cands.length > 1;
        const firstCand = cands[0] || m;
        const vaultColHtml = hasMulti
          ? `
            <span class="ebay-cand-label">⚠️ ${cands.length} vault cards match — choose which submission/card to mark Sold:</span>
            <select class="ebay-cand-select" data-idx="${idx}">
              ${cands.map((cd) => {
                const bits = [
                  cd.submission_title || "Submission",
                  cd.card_name || "Card",
                  cd.card_number ? `#${cd.card_number}` : "",
                  cd.actual_grade ? `Grade ${cd.actual_grade}` : "",
                  cd.cert_number ? `Cert #${cd.cert_number}` : "",
                ].filter(Boolean);
                return `<option value="${cd.card_id}">${escapeHtml(bits.join(" • "))}</option>`;
              }).join("")}
            </select>
            <div class="ebay-cand-profit" data-idx="${idx}">${renderProfitHtml(m.sold_for, firstCand.total_cost)}</div>
          `
          : `
            <div style="font-size:14.5px;font-weight:700;color:var(--text);">${escapeHtml(m.card_name)} ${m.card_number ? `<span class="muted">#${escapeHtml(m.card_number)}</span>` : ""}</div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12.5px;">
              <span class="badge badge-${escapeHtml(m.submission_company || 'PSA')}" style="font-size:11px;">${escapeHtml(m.submission_company || "Vault")}</span>
              <span style="font-weight:600;">${escapeHtml(m.submission_title)}</span>
              ${m.actual_grade ? `<span class="badge" style="font-size:11px;">Grade ${escapeHtml(m.actual_grade)}</span>` : ""}
              ${m.cert_number ? `<span class="muted">Cert #${escapeHtml(m.cert_number)}</span>` : ""}
              <span class="badge" style="font-size:10.5px;opacity:0.85;">${escapeHtml(m.match_reason || "Matched")}</span>
            </div>
            <div class="ebay-cand-profit" data-idx="${idx}">${renderProfitHtml(Number(m.sold_for || 0) - Number(m.selling_fees || 0), m.total_cost)}</div>
          `;

        return `
          <div class="ebay-match-row ${hasMulti ? "has-multi" : ""}" data-idx="${idx}" data-multi="${hasMulti ? "1" : "0"}" data-search="${escapeHtml((m.card_name + " " + m.submission_title + " " + m.item_title + " " + (m.cert_number || "")).toLowerCase())}">
            <input type="checkbox" class="ebay-match-cb" data-idx="${idx}" checked style="width:18px;height:18px;cursor:pointer;" />
            <div class="ebay-thumb-wrap" data-idx="${idx}">
              ${renderThumbHtml(firstCand.image_url || m.image_url, firstCand.card_name || m.card_name)}
            </div>
            <div class="ebay-vault-col">
              ${vaultColHtml}
            </div>
            <div class="ebay-sale-col">
              <div style="font-size:11.5px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:0.3px;">Sold on eBay • ${escapeHtml(m.sale_date || "Date N/A")}</div>
              <div style="font-size:13.5px;font-weight:600;line-height:1.35;">${escapeHtml(m.item_title)}</div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px;margin-top:2px;">
                <strong style="color:var(--gem);font-size:15px;">${fmtMoney(m.sold_for)}</strong>
                ${m.selling_fees ? `<span class="muted">Fees: -${fmtMoney(m.selling_fees)}</span>` : ""}
                ${m.selling_fees ? `<span style="color:var(--accent);font-weight:600;">Net: ${fmtMoney(m.net_sales ?? (Number(m.sold_for || 0) - Number(m.selling_fees || 0)))}</span>` : ""}
                ${m.shipping_collected ? `<span class="muted">Ship: ${fmtMoney(m.shipping_collected)}</span>` : ""}
                ${m.ebay_tax ? `<span class="muted">Tax: ${fmtMoney(m.ebay_tax)}</span>` : ""}
              </div>
            </div>
          </div>`;
      }).join("")
    : `<div class="muted" style="padding:24px;text-align:center;font-size:14px;background:var(--surface);border-radius:10px;border:1px solid var(--border);">No existing vault cards matched these eBay titles. You can still create an "eBay Sales" bookkeeping submission below or download the clean CSV.</div>`;

  bodyEl.innerHTML = `
    <div class="ebay-kpi-strip">
      <div class="ebay-kpi-box"><div class="ebay-kpi-label">Total Sales</div><div class="ebay-kpi-val">${res.total_items}</div></div>
      <div class="ebay-kpi-box"><div class="ebay-kpi-label">Matched Vault Cards</div><div class="ebay-kpi-val" style="color:var(--gem);">${matched.length}</div></div>
      <div class="ebay-kpi-box"><div class="ebay-kpi-label">Unmatched Sales</div><div class="ebay-kpi-val">${unmatched.length}</div></div>
      <div class="ebay-kpi-box"><div class="ebay-kpi-label">Gross Sales</div><div class="ebay-kpi-val">${fmtMoney(res.gross_sales)}</div></div>
      <div class="ebay-kpi-box"><div class="ebay-kpi-label">Shipping / eBay Tax</div><div class="ebay-kpi-val" style="font-size:15px;">${fmtMoney(res.total_shipping_collected)} / ${fmtMoney(res.total_ebay_tax)}</div></div>
    </div>
    ${matched.length ? `
    <div class="ebay-toolbar">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <input type="text" id="ebay-review-search" placeholder="Search matched cards, subs, or eBay titles..." style="min-width:250px;font-size:13px;padding:7px 11px;" />
        <button type="button" class="filter-pill active" data-ebay-filter="all">All Matched (${matched.length})</button>
        ${multiCount ? `<button type="button" class="filter-pill" data-ebay-filter="multi">⚠️ Multiple Sub Matches (${multiCount})</button>` : ""}
      </div>
      <div style="display:flex;align-items:center;gap:8px;">
        <button type="button" class="btn btn-ghost btn-sm" id="ebay-select-all-btn">Select All</button>
        <button type="button" class="btn btn-ghost btn-sm" id="ebay-deselect-all-btn">Deselect All</button>
      </div>
    </div>` : ""}
    <div class="ebay-match-list">${matchRowsHtml}</div>
  `;

  if (footerEl) footerEl.style.display = "flex";
  modal.style.display = "flex";
  updateFooterSummary();

  // Wire row checkboxes & candidate dropdowns
  bodyEl.querySelectorAll(".ebay-match-cb").forEach((cb) => {
    cb.addEventListener("change", () => {
      const row = bodyEl.querySelector(`.ebay-match-row[data-idx="${cb.dataset.idx}"]`);
      if (row) row.classList.toggle("is-unchecked", !cb.checked);
      updateFooterSummary();
    });
  });

  const bindEbayThumbHover = (imgEl) => {
    if (!imgEl) return;
    const previewBox = $("thumb-hover-preview");
    const previewImg = $("thumb-hover-img");
    const positionPreview = (ev) => {
      if (!previewBox) return;
      const pad = 18;
      const boxW = previewBox.offsetWidth || 320;
      const boxH = previewBox.offsetHeight || 420;
      let left = ev.clientX + pad;
      if (left + boxW > window.innerWidth - 12) {
        left = Math.max(12, ev.clientX - boxW - pad);
      }
      let top = ev.clientY - boxH / 2;
      top = Math.max(12, Math.min(window.innerHeight - boxH - 12, top));
      previewBox.style.left = `${left}px`;
      previewBox.style.top = `${top}px`;
    };
    imgEl.addEventListener("mouseenter", (ev) => {
      if (!previewBox || !previewImg) return;
      previewImg.src = imgEl.src;
      previewBox.style.display = "block";
      positionPreview(ev);
    });
    imgEl.addEventListener("mousemove", positionPreview);
    imgEl.addEventListener("mouseleave", () => {
      if (previewBox) previewBox.style.display = "none";
    });
  };

  bodyEl.querySelectorAll(".ebay-thumb-wrap img").forEach(bindEbayThumbHover);

  bodyEl.querySelectorAll(".ebay-cand-select").forEach((sel) => {
    sel.addEventListener("change", () => {
      const idx = Number(sel.dataset.idx);
      const m = matched[idx];
      const cand = (m?.candidates || []).find((c) => String(c.card_id) === String(sel.value));
      if (!cand) return;
      const thumbWrap = bodyEl.querySelector(`.ebay-thumb-wrap[data-idx="${idx}"]`);
      if (thumbWrap) {
        thumbWrap.innerHTML = renderThumbHtml(cand.image_url, cand.card_name);
        bindEbayThumbHover(thumbWrap.querySelector("img"));
      }
      const profitEl = bodyEl.querySelector(`.ebay-cand-profit[data-idx="${idx}"]`);
      if (profitEl) profitEl.innerHTML = renderProfitHtml(Number(m.sold_for || 0) - Number(m.selling_fees || 0), cand.total_cost);
    });
  });

  // Search & filter pills
  let activeFilter = "all";
  const applyReviewFilter = () => {
    const q = ($("ebay-review-search")?.value || "").trim().toLowerCase();
    bodyEl.querySelectorAll(".ebay-match-row").forEach((row) => {
      const matchesQ = !q || (row.dataset.search || "").includes(q);
      const matchesMulti = activeFilter !== "multi" || row.dataset.multi === "1";
      row.style.display = matchesQ && matchesMulti ? "grid" : "none";
    });
  };
  $("ebay-review-search")?.addEventListener("input", applyReviewFilter);
  bodyEl.querySelectorAll("[data-ebay-filter]").forEach((pill) => {
    pill.addEventListener("click", () => {
      bodyEl.querySelectorAll("[data-ebay-filter]").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      activeFilter = pill.dataset.ebayFilter;
      applyReviewFilter();
    });
  });
  $("ebay-select-all-btn")?.addEventListener("click", () => {
    bodyEl.querySelectorAll(".ebay-match-cb").forEach((cb) => {
      cb.checked = true;
      const row = bodyEl.querySelector(`.ebay-match-row[data-idx="${cb.dataset.idx}"]`);
      if (row) row.classList.remove("is-unchecked");
    });
    updateFooterSummary();
  });
  $("ebay-deselect-all-btn")?.addEventListener("click", () => {
    bodyEl.querySelectorAll(".ebay-match-cb").forEach((cb) => {
      cb.checked = false;
      const row = bodyEl.querySelector(`.ebay-match-row[data-idx="${cb.dataset.idx}"]`);
      if (row) row.classList.add("is-unchecked");
    });
    updateFooterSummary();
  });

  if (confirmBtn) {
    confirmBtn.onclick = async () => {
      confirmBtn.disabled = true;
      confirmBtn.textContent = "Applying...";
      const checkedIdxs = new Set(Array.from(bodyEl.querySelectorAll(".ebay-match-cb:checked")).map((cb) => Number(cb.dataset.idx)));
      const selectedMatched = matched
        .map((m, idx) => {
          if (!checkedIdxs.has(idx)) return null;
          const sel = bodyEl.querySelector(`.ebay-cand-select[data-idx="${idx}"]`);
          return sel ? { ...m, card_id: Number(sel.value) } : m;
        })
        .filter(Boolean);
      const skippedMatchedAsNew = matched.filter((_, idx) => !checkedIdxs.has(idx));
      const allForNewSub = [...unmatched, ...skippedMatchedAsNew];
      const createUnmatched = Boolean(unmatchedCb?.checked) && allForNewSub.length > 0;
      try {
        const cRes = await apiJson("/api/ebay/confirm-sales", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            matched_updates: selectedMatched,
            unmatched_items: allForNewSub,
            create_unmatched_sub: createUnmatched,
            sub_title: subTitleInput ? subTitleInput.value.trim() : "",
          }),
        });
        showToast(cRes.message);
        closeEbayModal();
        if (onApplied) onApplied(cRes);
      } catch (err) {
        showToast(`Confirm failed: ${err.message}`);
        updateFooterSummary();
      }
    };
  }

  const noSoldBtn = $("btn-ebay-import-no-sold");
  if (noSoldBtn) {
    noSoldBtn.disabled = false;
    noSoldBtn.textContent = "📥 Import Without Marking Sold";
    noSoldBtn.onclick = async () => {
      const allItems = res.items || [...matched, ...unmatched];
      if (!allItems.length) return;
      noSoldBtn.disabled = true;
      noSoldBtn.textContent = "Importing...";
      try {
        const cRes = await apiJson("/api/ebay/confirm-sales", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            matched_updates: [],
            unmatched_items: allItems,
            create_unmatched_sub: true,
            sub_title: subTitleInput ? subTitleInput.value.trim() : "",
          }),
        });
        showToast(`Imported ${allItems.length} eBay sales without marking any vault cards Sold.`);
        closeEbayModal();
        if (onApplied) onApplied(cRes);
      } catch (err) {
        showToast(`Import failed: ${err.message}`);
        noSoldBtn.disabled = false;
        noSoldBtn.textContent = "📥 Import Without Marking Sold";
      }
    };
  }
}

function applyViewPrefs() {
  const mode = localStorage.getItem("tcg_view_mode") || "cards";
  const isList = mode === "list";
  const sg = $("submissions-grid");
  if (sg) {
    sg.classList.toggle("list-mode", isList);
    sg.classList.remove("size-sm", "size-md", "size-lg");
  }
  const cl = $("detail-cards-list");
  if (cl) {
    cl.classList.toggle("list-mode", isList);
    cl.classList.remove("size-sm", "size-md", "size-lg");
  }
  if ($("btn-home-view-mode")) $("btn-home-view-mode").textContent = isList ? "⊞ Cards" : "☰ List";
  if ($("btn-sub-view-mode")) $("btn-sub-view-mode").textContent = isList ? "⊞ Cards" : "☰ List";
}

document.addEventListener("DOMContentLoaded", () => {
  applyTheme(getTheme());
applyPokeballSprites(localStorage.getItem("tcg_pokeball_sprites") === "true");
applyCardOpacity(localStorage.getItem("tcg_card_opacity") || "100");
  loadBrandSettings();

  // Click outside any modal backdrop to close
  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.style.display = "none";
    });
  });

  // Brand customization modal
  $("btn-edit-brand").addEventListener("click", async (e) => {
    e.stopPropagation();
    try {
      const b = await apiJson("/api/brand");
      $("brand-name-input").value = b.brand_name || "";
      $("brand-subtitle-input").value = b.brand_subtitle || "";
    } catch {}
    $("brand-icon-file").value = "";
    $("brand-modal").style.display = "flex";
  });
  $("btn-close-brand").addEventListener("click", () => ($("brand-modal").style.display = "none"));
  $("brand-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("brand_name", $("brand-name-input").value.trim() || "TCG Grading Vault");
    fd.append("brand_subtitle", $("brand-subtitle-input").value.trim());
    fd.append("reset_icon", "false");
    const iconFile = $("brand-icon-file").files[0];
    if (iconFile) fd.append("icon", iconFile);
    const b = await apiJson("/api/brand", { method: "POST", body: fd });
    applyBrandUI(b);
    $("brand-modal").style.display = "none";
    showToast("Vault branding updated!");
  });
  $("btn-reset-brand-icon").addEventListener("click", async () => {
    const fd = new FormData();
    fd.append("brand_name", $("brand-name-input").value.trim() || "TCG Grading Vault");
    fd.append("brand_subtitle", $("brand-subtitle-input").value.trim());
    fd.append("reset_icon", "true");
    const b = await apiJson("/api/brand", { method: "POST", body: fd });
    applyBrandUI(b);
    showToast("Reset to default icon!");
  });

  // Fanatics CSV Import modal inside Submission Detail
  $("btn-open-fanatics-col-sync").addEventListener("click", () => {
    $("fanatics-col-modal").style.display = "flex";
  });
  $("btn-close-fanatics-col").addEventListener("click", () => ($("fanatics-col-modal").style.display = "none"));
  $("btn-cancel-fanatics-col").addEventListener("click", () => ($("fanatics-col-modal").style.display = "none"));
  $("fanatics-col-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.currentSubId) return;
    const btn = $("btn-submit-fanatics-col");
    btn.disabled = true;
    btn.textContent = "Syncing...";
    try {
      const res = await apiJson(`/api/submissions/${state.currentSubId}/sync-fanatics-collection`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: $("fanatics-col-url").value.trim(),
          win_x: Math.round(window.screenX || 0),
          win_y: Math.round(window.screenY || 0),
          win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
          win_h: Math.round(window.outerHeight || window.innerHeight || 800),
          force_replace: Boolean($("fanatics-col-force")?.checked),
        }),
      });
      $("fanatics-col-modal").style.display = "none";
      showToast(res.message);
      openSubmission(state.currentSubId, false, "preserve");
    } catch (err) {
      showToast(`Sync failed: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔗 Sync Links & Photos";
    }
  });


  $("btn-sub-import-results")?.addEventListener("click", () => {
    if (!state.currentSubId) return;
    $("sub-results-file")?.click();
  });
  $("sub-results-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file || !state.currentSubId) return;
    const btn = $("btn-sub-import-results");
    if (btn) { btn.disabled = true; btn.textContent = "Importing Results..."; }
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiJson(`/api/submissions/${state.currentSubId}/import-results`, { method: "POST", body: fd });
      showToast(`${res.format_detected}: updated ${res.updated_count} card(s), added ${res.created_count} new.`);
      await openSubmission(state.currentSubId, false, "preserve");
      if (res.cards_to_pull && res.cards_to_pull.length) {
        await runBatchCertPull(res.cards_to_pull, btn, "📥 Import Grading Results");
      }
    } catch (err) {
      showToast(`Results import failed: ${err.message}`);
    } finally {
      e.target.value = "";
      if (btn) { btn.disabled = false; btn.textContent = "📥 Import Grading Results"; }
    }
  });

  async function uploadPsaVaultCsv(file, subId, btnEl, defaultLabel) {
    if (!file) return;
    if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Importing PSA CSV..."; }
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (subId) fd.append("submission_id", String(subId));
      const res = await apiJson("/api/psa/import-collection-csv", { method: "POST", body: fd });
      const parts = [];
      if (res.matched_count) parts.push(`updated ${res.matched_count} existing card(s) across ${res.updated_submissions_count} sub(s)`);
      if (res.created_count) parts.push(`created new sub with ${res.created_count} unmatched card(s)`);
      if (subId && res.unmatched_count) parts.push(`${res.unmatched_count} row(s) not in this sub skipped`);
      showToast(`PSA Vault CSV: ${parts.join(" • ") || "no matching cards found in this sub"}.`);
      if (res.created_submission_id && !subId) {
        await openSubmission(res.created_submission_id);
      } else if (subId) {
        await openSubmission(subId, false, "preserve");
        loadHome(false);
      } else {
        await loadHome(false, "preserve");
      }
    } catch (err) {
      showToast(`PSA Vault CSV import failed: ${err.message}`);
    } finally {
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = defaultLabel; }
    }
  }

  $("btn-home-import-psa-vault")?.addEventListener("click", () => $("home-psa-vault-file")?.click());
  $("home-psa-vault-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    await uploadPsaVaultCsv(file, null, $("btn-home-import-psa-vault"), "🏛️ PSA Vault CSV");
  });

  $("btn-sub-import-psa-vault")?.addEventListener("click", () => {
    if (!state.currentSubId) return;
    $("sub-psa-vault-file")?.click();
  });
  $("sub-psa-vault-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!state.currentSubId) return;
    await uploadPsaVaultCsv(file, state.currentSubId, $("btn-sub-import-psa-vault"), "🏛️ Import PSA Vault CSV");
  });

  $("btn-sub-import-ebay")?.addEventListener("click", () => {
    if (!state.currentSubId) return;
    $("sub-ebay-csv-file")?.click();
  });
  $("sub-ebay-csv-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file || !state.currentSubId) return;
    const btn = $("btn-sub-import-ebay");
    if (btn) { btn.disabled = true; btn.textContent = "Matching Sales..."; }
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("submission_id", String(state.currentSubId));
      const res = await apiJson("/api/ebay/import-sales", { method: "POST", body: fd });
      openEbayReviewModal(res, () => {
        openSubmission(state.currentSubId, false, "preserve");
      });
    } catch (err) {
      showToast(`eBay import failed: ${err.message}`);
    } finally {
      e.target.value = "";
      if (btn) { btn.disabled = false; btn.textContent = "🧾 Import eBay Sales"; }
    }
  });

  $("btn-open-fanatics-csv").addEventListener("click", () => {
    $("fanatics-csv-form").reset();
    $("fanatics-csv-modal").style.display = "flex";
  });
  $("btn-close-fanatics-csv").addEventListener("click", () => ($("fanatics-csv-modal").style.display = "none"));
  $("btn-cancel-fanatics-csv").addEventListener("click", () => ($("fanatics-csv-modal").style.display = "none"));
  $("fanatics-csv-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("fanatics-csv-file").files[0];
    if (!file || !state.currentSubId) return;
    const btn = $("btn-submit-fanatics-csv");
    btn.disabled = true;
    btn.textContent = "Importing...";
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiJson(`/api/submissions/${state.currentSubId}/import-fanatics-csv`, { method: "POST", body: fd });
      $("fanatics-csv-modal").style.display = "none";
      showToast(res.message);
      openSubmission(state.currentSubId, false, "preserve");
    } catch (err) {
      showToast(`CSV import failed: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Import & Populate Cards";
    }
  });

  $("nav-home").addEventListener("click", async () => {
    if (state.currentView === "view-card") await saveCurrentCardChanges(true);
    loadHome();
  });
  $("btn-home-nav").addEventListener("click", async () => {
    if (state.currentView === "view-card") await saveCurrentCardChanges(true);
    loadHome();
  });

  let homeSearchTimer = null;
  $("home-card-search").addEventListener("input", (e) => {
    const q = e.target.value.trim();
    clearTimeout(homeSearchTimer);
    if (!q) {
      $("home-card-results").style.display = "none";
      $("submissions-grid").style.display = "grid";
      return;
    }
    homeSearchTimer = setTimeout(async () => {
      const ql = q.toLowerCase();
      const qNorm = ql.replace(/^#+/, "").trim();
      let subPool = state.allSubmissions && state.allSubmissions.length ? state.allSubmissions : (state.submissions || []);
      if (!subPool.length) {
        try {
          subPool = await apiJson("/api/submissions");
          state.allSubmissions = subPool;
        } catch {}
      }
      const subMatches = (subPool || []).filter((s) => {
        const subNums = String(s.submission_number || "")
          .split(",")
          .map((x) => x.trim().toLowerCase())
          .filter(Boolean);
        const numMatch = subNums.some((n) => n.includes(ql) || (qNorm && n.includes(qNorm))) ||
          String(s.submission_number || "").toLowerCase().includes(ql);
        return (
          numMatch ||
          (s.title || "").toLowerCase().includes(ql) ||
          (s.company || "").toLowerCase().includes(ql)
        );
      });
      const matches = await apiJson(`/api/cards?q=${encodeURIComponent(q)}`);
      $("submissions-grid").style.display = "none";
      const box = $("home-card-results");
      box.style.display = "block";
      let html = "";
      if (subMatches.length) {
        html += `<div class="muted" style="margin-bottom:10px;font-size:13px;">Found <strong>${subMatches.length}</strong> matching submission${subMatches.length === 1 ? "" : "s"}:</div>`;
        html += `<div class="tiles-grid" id="home-search-subs-grid" style="margin-bottom:18px;"></div>`;
      }
      if (matches.length || !subMatches.length) {
        html += `<div class="muted" style="margin-bottom:10px;font-size:13px;">Found <strong>${matches.length}</strong> matching card${matches.length === 1 ? "" : "s"} across all submissions:</div><div class="cards-list" id="home-search-cards-list"></div>`;
      }
      box.innerHTML = html;
      if (subMatches.length) {
        const subGrid = $("home-search-subs-grid");
        subMatches.forEach((s) => {
          const gd = calcGradingDays(s.grading_started_date, s.grading_finished_date);
          const gradingDaysPill = gd
            ? `<span class="pill pill-grading-days">${gd.stopped ? "✓" : "⏱️"} ${gd.biz} biz • ${gd.cal} cal days</span>`
            : "";
          const gemPill = s.graded_with_grade_count > 0 ? `<span class="pill pill-gem">Gem ${s.gem_rate}%</span>` : "";
          const thumbsHtml = (s.preview_images || []).length
            ? s.preview_images.map((p) => `<img src="${resolveImgSrc(p)}" alt="Card" class="home-tile-thumb" />`).join("")
            : `<div class="tile-thumbs-empty">No card photos yet</div>`;
          const profitClass = s.realized_profit >= 0 ? "profit-pos" : "profit-neg";
          const tile = document.createElement("div");
          tile.className = "tile";
          tile.innerHTML = `
            <div>
              <div class="tile-header">
                <div class="tile-top">
                  <span class="badge badge-${s.submit_channel === "eBay" ? "eBay" : s.company}">${s.submit_channel === "eBay" ? "eBay" : s.company}</span>
                  <div class="tile-top-badges">
                    ${gemPill}
                    <span class="pill">${s.status}</span>
                  </div>
                </div>
                ${gradingDaysPill ? `<div class="tile-sub-row"><div class="tile-days-slot">${gradingDaysPill}</div></div>` : ""}
              </div>
              <div class="tile-title">${escapeHtml(s.title)}</div>
              <div class="tile-meta">${s.submitted_date || "No date"}${s.submission_number ? ` • #${escapeHtml(s.submission_number)}` : ""}${s.submit_channel ? ` • via ${escapeHtml(s.submit_channel)}` : ""}</div>
              <div class="tile-thumbs">${thumbsHtml}</div>
            </div>
            <div class="tile-footer">
              <span><strong>${s.card_count}</strong> cards</span>
              <span>Cost <strong>${fmtMoney(s.total_cost)}</strong>${s.sold_count > 0 ? ` • <span class="${profitClass}">${fmtMoney(s.realized_profit)}</span>` : ""}</span>
            </div>`;
          tile.addEventListener("click", () => openSubmission(s.id));
          subGrid.appendChild(tile);
        });
      }
      if ($("home-search-cards-list")) {
        renderReadOnlyCardsList($("home-search-cards-list"), matches, `No cards or submissions match "${q}".`);
      }
    }, 180);
  });

  $("btn-open-all-cards").addEventListener("click", () => openAllCardsView(true));
  $("btn-all-cards-back").addEventListener("click", () => loadHome(true, "restore"));
  $("all-cards-search").addEventListener("input", applyAllCardsFilterAndSort);
  $("all-cards-company").addEventListener("change", applyAllCardsFilterAndSort);
  initMultiLangFilter("all-cards-lang-dropdown", "all-cards-lang-btn", "all-cards-lang-menu", state.allCardsSelectedLanguages, applyAllCardsFilterAndSort);
  $("all-cards-sort").addEventListener("change", applyAllCardsFilterAndSort);

  $("sort-select").addEventListener("change", loadHome);
  $("filter-company").addEventListener("change", loadHome);
  $("filter-status").addEventListener("change", loadHome);

  // Drag-and-drop on all .dropzone file inputs
  document.querySelectorAll(".dropzone").forEach((dz) => {
    const input = $(dz.dataset.input);
    if (!input) return;
    ["dragenter", "dragover"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.remove("drag-over");
      });
    });
    dz.addEventListener("drop", (e) => {
      if (dz.id === "wiz-photo-dropzone" || dz.id === "wiz-unified-dropzone") return;
      const files = e.dataTransfer?.files;
      if (!files || !files.length) return;
      if (files.length >= 2 && (input.id === "wiz-raw-front" || input.id === "wiz-raw-back")) {
        classifyAndAssignWizardRawPair(files[0], files[1]);
        return;
      }
      if (files.length >= 2 && (input.id === "edit-raw-front-file" || input.id === "edit-raw-back-file")) {
        uploadRawPair(files[0], files[1]);
        return;
      }
      const dt = new DataTransfer();
      dt.items.add(files[0]);
      input.files = dt.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      showToast(`Attached ${files[0].name}`);
    });
  });

  // Drag-and-drop directly onto Card Detail's 4 photo slots
  document.querySelectorAll(".drop-slot").forEach((slot) => {
    ["dragenter", "dragover"].forEach((ev) => {
      slot.addEventListener(ev, (e) => {
        e.preventDefault();
        slot.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      slot.addEventListener(ev, (e) => {
        e.preventDefault();
        slot.classList.remove("drag-over");
      });
    });
    slot.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length) {
        if (files.length >= 2 && slot.dataset.side.startsWith("raw_")) {
          uploadRawPair(files[0], files[1]);
          return;
        }
        uploadDroppedCardScan(slot.dataset.side, files[0]);
        return;
      }
      const draggedUrl = extractDraggedImageUrl(e.dataTransfer);
      if (draggedUrl) {
        uploadDroppedImageUrl(slot.dataset.side, draggedUrl);
      }
    });
  });

  // Share Stats Infographic Buttons
  $("btn-share-overall").addEventListener("click", () => {
    openInfographicModal("/api/infographic/overall", "Share Overall Grading Stats", "grading_stats.png");
  });
  $("btn-share-sub").addEventListener("click", () => {
    openInfographicModal(`/api/infographic/submission/${state.currentSubId}`, "Share Submission Stats", `submission_${state.currentSubId}_stats.png`);
  });
  $("btn-share-card").addEventListener("click", () => {
    openInfographicModal(`/api/infographic/card/${state.currentCardId}`, "Share Card Stats", `card_${state.currentCardId}_stats.png`);
  });
  $("btn-close-share").addEventListener("click", () => ($("share-modal").style.display = "none"));
  document.querySelectorAll("[data-share-theme]").forEach((btn) => {
    btn.addEventListener("click", () => setInfographicTheme(btn.dataset.shareTheme));
  });

  // Collectr Export Modal
  const csvEsc = (v) => {
    const s = String(v ?? "");
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const buildCollectrCsvText = () => {
    const sub = state.currentSubData || {};
    const cards = state.currentSubCards || [];
    const headers = [
      "Quantity", "Card Name", "Set Name", "Collector Number", "Variant",
      "Language", "Condition", "Graded", "Grading Company", "Grade",
      "Cert Number", "Purchase Price"
    ];
    const rows = [headers.join(",")];
    for (const c of cards) {
      const nm = (c.card_name || "").trim();
      const nmLow = nm.toLowerCase();
      let variant = "";
      if (nmLow.includes("master ball")) variant = "Master Ball Reverse Holo";
      else if (nmLow.includes("poke ball") || nmLow.includes("pokeball")) variant = "Poke Ball Reverse Holo";
      else if (nmLow.includes("reverse holo") || nmLow.includes("reverse foil")) variant = "Reverse Holofoil";
      else if (nmLow.includes("full art")) variant = "Full Art";
      else if (nmLow.includes("holo")) variant = "Holofoil";

      let lang = "English";
      if (/\b(japanese|jpn|jp)\b/i.test(nm + " " + (c.set_name || ""))) lang = "Japanese";
      else if (/\b(chinese|chs|cht)\b/i.test(nm + " " + (c.set_name || ""))) lang = "Chinese";
      else if (/\b(korean|kor)\b/i.test(nm + " " + (c.set_name || ""))) lang = "Korean";

      const isGraded = Boolean((c.actual_grade || "").trim() || (c.cert_number || "").trim());
      rows.push([
        "1",
        csvEsc(nm),
        csvEsc(c.set_name || ""),
        csvEsc(c.card_number || ""),
        csvEsc(variant),
        csvEsc(lang),
        "Near Mint",
        isGraded ? "Yes" : "No",
        csvEsc(isGraded ? (sub.company || "") : ""),
        csvEsc(c.actual_grade || ""),
        csvEsc(c.cert_number || ""),
        Number(c.total_cost || 0).toFixed(2),
      ].join(","));
    }
    return rows.join("\n");
  };
  if ($("btn-export-collectr")) {
    $("btn-export-collectr").addEventListener("click", () => {
      if (!state.currentSubCards || !state.currentSubCards.length) {
        showToast("No cards in this submission to export.");
        return;
      }
      $("collectr-export-preview").value = buildCollectrCsvText();
      $("collectr-export-modal").style.display = "flex";
    });
  }
  $("btn-close-collectr")?.addEventListener("click", () => ($("collectr-export-modal").style.display = "none"));

  // Export Submission Bundle (.zip)
  $("btn-export-sub-bundle")?.addEventListener("click", () => {
    if (!state.currentSubId) return;
    window.location.href = `/api/submissions/${state.currentSubId}/export-bundle`;
    showToast("Downloading portable submission bundle (.zip)...");
  });

  // Import Submission Bundle Modal (Home)
  $("btn-open-import-bundle")?.addEventListener("click", async () => {
    try {
      const info = await apiJson("/api/shared-submissions");
      if ($("shared-subs-folder-path") && info.folder) {
        $("shared-subs-folder-path").textContent = info.folder;
      }
    } catch (_) {}
    if ($("import-bundle-files")) $("import-bundle-files").value = "";
    $("import-bundle-modal").style.display = "flex";
  });
  $("btn-close-import-bundle")?.addEventListener("click", () => ($("import-bundle-modal").style.display = "none"));
  $("btn-cancel-import-bundle")?.addEventListener("click", () => ($("import-bundle-modal").style.display = "none"));
  $("btn-sync-shared-folder")?.addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/submissions/sync-shared", { method: "POST" });
      $("import-bundle-modal").style.display = "none";
      await loadHome(false, "preserve");
      if (res.imported_count > 0) {
        showToast(`Imported ${res.imported_count} submission bundle(s) from shared folder!`);
      } else if ((res.non_bundle_files || []).length > 0) {
        showToast(`No *_sub.zip bundles found. Found ${res.non_bundle_files.length} non-bundle file(s) (${res.non_bundle_files[0]}) — use '+ New Submission' for PSA/CGC/eBay files.`);
      } else {
        showToast("No new *_sub.zip bundles found in data/shared_submissions/.");
      }
    } catch (err) {
      showToast(`Sync failed: ${err.message}`);
    }
  });
  $("btn-confirm-import-bundle")?.addEventListener("click", async () => {
    const fEl = $("import-bundle-files");
    if (!fEl || !fEl.files || !fEl.files.length) {
      showToast("Choose one or more *_sub.zip files first.");
      return;
    }
    const fd = new FormData();
    for (const f of fEl.files) fd.append("files", f);
    try {
      const res = await apiJson("/api/submissions/import-bundle", { method: "POST", body: fd });
      $("import-bundle-modal").style.display = "none";
      showToast(res.message || "Submission(s) imported!");
      await loadHome(false, "preserve");
    } catch (err) {
      showToast(`Import failed: ${err.message}`);
    }
  });
  $("btn-copy-collectr-csv")?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("collectr-export-preview").value);
      showToast("Collectr CSV copied to clipboard!");
    } catch {
      $("collectr-export-preview").select();
      document.execCommand("copy");
      showToast("Collectr CSV copied!");
    }
  });
  const triggerTextDownload = (content, ext, mime) => {
    const slug = (state.currentSubData?.title || "submission").replace(/[^a-z0-9_-]+/gi, "_").replace(/^_+|_+$/g, "") || "submission";
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${slug}_collectr.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  };
  $("btn-download-collectr-csv")?.addEventListener("click", () => {
    triggerTextDownload($("collectr-export-preview").value, "csv", "text/csv;charset=utf-8;");
    showToast("Downloaded Collectr .csv!");
  });
  $("btn-download-collectr-txt")?.addEventListener("click", () => {
    triggerTextDownload($("collectr-export-preview").value, "txt", "text/plain;charset=utf-8;");
    showToast("Downloaded Collectr .txt!");
  });
  $("btn-copy-infographic").addEventListener("click", async () => {
    try {
      const resp = await fetch($("share-preview-img").src);
      const blob = await resp.blob();
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      showToast("Stats infographic copied to clipboard!");
    } catch {
      showToast("Use Download PNG to save the infographic.");
    }
  });

  // Settings / Theme Modal
  $("btn-page-help").addEventListener("click", () => {
    renderHelpTab(state.currentView || "view-home");
    $("help-modal").style.display = "flex";
  });
  $("btn-close-help").addEventListener("click", () => ($("help-modal").style.display = "none"));
  $("btn-done-help").addEventListener("click", () => ($("help-modal").style.display = "none"));
  $("btn-open-about")?.addEventListener("click", async () => {
    $("about-modal").style.display = "flex";
    let ver = CURRENT_APP_VERSION;
    try {
      const vRes = await apiJson("/api/version");
      if (vRes?.version) ver = String(vRes.version).replace(/^v/i, "").trim();
    } catch {}
    if ($("about-version-badge")) $("about-version-badge").textContent = `v${ver}`;
    if ($("about-current-version")) $("about-current-version").textContent = `v${ver}`;
  });
  $("btn-close-about")?.addEventListener("click", () => ($("about-modal").style.display = "none"));
  $("btn-done-about")?.addEventListener("click", () => ($("about-modal").style.display = "none"));
  
  // v0.80 Wire-ups: Home/End keys, Back to Top, Check Updates, In-App Tabs, Stream Showcase, Bulk Share Graphic, Auctions
  document.addEventListener("keydown", (e) => {
    const tag = (e.target?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    if (e.key === "Home") {
      e.preventDefault();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else if (e.key === "End") {
      e.preventDefault();
      window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" });
    } else if ($("showcase-modal")?.style.display === "flex") {
      if (e.key === "ArrowRight" && showcaseIdx < showcaseCards.length - 1) { showcaseIdx++; renderStreamerShowcase(); }
      else if (e.key === "ArrowLeft" && showcaseIdx > 0) { showcaseIdx--; renderStreamerShowcase(); }
      else if (e.key === "Escape") $("showcase-modal").style.display = "none";
    }
  });
  $("btn-back-to-top")?.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
  $("btn-close-inapp-drawer")?.addEventListener("click", () => { inAppTabs.length = 0; renderInAppTabs(); });

  // Route Card Detail pricing link to In-App Popup; route all other external links to System Default Browser
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (!a) return;
    if (a.id === "btn-download-infographic" || a.id === "btn-download-auctions-html" || a.hasAttribute("download")) return;
    const href = (a.getAttribute("href") || "").trim();
    if (!href.startsWith("http://") && !href.startsWith("https://")) return;
    e.preventDefault();
    e.stopPropagation();
    if (a.id === "link-pc-url") {
      openInAppTab(href, a.textContent.trim() || "Pricing");
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    openExternalUrl(href);
  });

  $("btn-check-updates")?.addEventListener("click", async () => {
    const box = $("update-check-box");
    const btn = $("btn-check-updates");
    if (!box) return;
    btn.disabled = true;
    box.style.display = "block";
    box.textContent = "Checking GitHub for newer releases...";
    try {
      const res = await apiJson("/api/check-updates");
      if (res.update_available) {
        box.innerHTML = `<strong>${escapeHtml(res.message)}</strong><div style="margin-top:6px;display:flex;gap:8px;flex-wrap:wrap;"><a href="${escapeHtml(res.download_url || res.release_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm">⬇ Download v${escapeHtml(res.latest_version)}</a><a href="${escapeHtml(res.release_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">Open GitHub Release ↗</a></div>`;
      } else {
        box.innerHTML = `<span>${escapeHtml(res.message)}</span> <a href="https://github.com/CellbineFiles/tcg-grading-vault/releases" target="_blank" rel="noopener noreferrer" style="color:var(--primary);margin-left:6px;">View Releases ↗</a>`;
      }
    } catch (err) {
      box.textContent = `Update check failed: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });

  $("btn-bulk-pull-value")?.addEventListener("click", async () => {
    const ids = [...state.selectedCardIds];
    if (!ids.length) return showToast("Select at least one card first.");
    const btn = $("btn-bulk-pull-value");
    if (btn) btn.disabled = true;
    const previews = [];
    try {
      for (let i = 0; i < ids.length; i++) {
        if (btn) btn.textContent = `🔍 ${i + 1}/${ids.length}...`;
        const cardObj = (state.currentSubCards || []).find((c) => c.id === ids[i]) || { id: ids[i], card_name: `Card #${ids[i]}` };
        try {
          const res = await apiJson(`/api/cards/${ids[i]}/fetch-value?preview=true`, { method: "POST" });
          previews.push({ card: cardObj, preview: res });
        } catch (err) {
          previews.push({
            card: cardObj,
            preview: { success: false, card_id: ids[i], card_name: cardObj.card_name, card_set: cardObj.set_name || "", card_number: cardObj.card_number || "", card_status: cardObj.status || "", message: err.message || "Lookup failed" },
          });
        }
      }
      openBulkVerifyValueModal(previews);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "💲 Pull Value";
      }
    }
  });

  $("btn-bulk-open-pc")?.addEventListener("click", () => {
    const ids = state.selectedCardIds;
    if (!ids.size) return showToast("Select at least one card first.");
    const cards = (state.currentSubCards || []).filter((c) => ids.has(c.id) && c.pricecharting_url);
    if (!cards.length) return showToast("None of the selected cards have a PriceCharting/TCGplayer link yet.");
    cards.forEach((c) => openExternalUrl(c.pricecharting_url));
  });

  $("btn-bulk-open-fanatics")?.addEventListener("click", () => {
    const ids = state.selectedCardIds;
    if (!ids.size) return showToast("Select at least one card first.");
    const cards = (state.currentSubCards || []).filter((c) => ids.has(c.id) && c.fanatics_url);
    if (!cards.length) return showToast("None of the selected cards have a Fanatics / listing link yet.");
    cards.forEach((c) => openExternalUrl(c.fanatics_url));
  });

  $("btn-bulk-showcase")?.addEventListener("click", () => {
    const ids = new Set(Array.from(state.selectedCardIds));
    const cards = (state.currentSubCards || []).filter((c) => ids.has(c.id));
    openStreamerShowcase(cards, `${state.currentSubData?.title || "Submission"} — Stream Showcase`);
  });
  $("btn-card-showcase")?.addEventListener("click", () => {
    if (state.currentCardData) openStreamerShowcase([state.currentCardData], state.currentCardData.card_name);
  });

  $("btn-bulk-export")?.addEventListener("click", () => {
    const ids = state.selectedCardIds;
    if (!ids.size) { showToast("Select at least one card first."); return; }
    const cards = (state.currentSubCards || []).filter((c) => ids.has(c.id));
    if (!cards.length) return;
    const hdr = ["Card Name", "Year", "Set Name", "Card #", "Language", "Grade", "Cert #", "Status", "Acq Cost", "Grading Cost", "Shipping Cost", "Market Value", "Sold Price", "URL"];
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const rows = cards.map((c) => [
      esc(c.card_name), esc(c.card_year), esc(c.set_name), esc(c.card_number),
      esc(c.language), esc(c.actual_grade), esc(c.cert_number), esc(c.status),
      c.acquisition_cost ?? 0, c.grading_cost ?? 0, c.shipping_cost ?? 0,
      c.market_value ?? "", c.sold_price ?? "", esc(c.fanatics_url || c.cert_lookup_url || ""),
    ].join(","));
    const blob = new Blob([[hdr.join(","), ...rows].join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `selected_cards_${cards.length}.csv`;
    a.click();
    showToast(`Exported ${cards.length} selected card(s) to CSV!`);
  });

  $("btn-bulk-share-graphic")?.addEventListener("click", () => {
    const ids = Array.from(state.selectedCardIds);
    if (!ids.length) { showToast("Select one or more cards first."); return; }
    openInfographicModal("", `${state.currentSubData?.title || "Selected"} (${ids.length} Cards)`, "selected_cards_showcase.png", ids);
  });

  $("btn-close-showcase")?.addEventListener("click", () => ($("showcase-modal").style.display = "none"));
  $("btn-showcase-prev")?.addEventListener("click", () => { if (showcaseIdx > 0) { showcaseIdx--; renderStreamerShowcase(); } });
  $("btn-showcase-next")?.addEventListener("click", () => { if (showcaseIdx < showcaseCards.length - 1) { showcaseIdx++; renderStreamerShowcase(); } });
  $("btn-showcase-flip")?.addEventListener("click", () => { showcaseBack = !showcaseBack; renderStreamerShowcase(); });
  $("btn-showcase-mode-toggle")?.addEventListener("click", () => { showcaseGridMode = !showcaseGridMode; renderStreamerShowcase(); });

  $("sub-card-size-slider")?.addEventListener("input", (e) => {
    const v = Number(e.target.value || 350);
    const listEl = $("detail-cards-list");
    if (listEl) {
      listEl.style.setProperty("--sub-card-w", `${v}px`);
      listEl.style.setProperty("--sub-scale", (v / 350).toFixed(3));
    }
  });

$("btn-about-versions")?.addEventListener("click", () => {
    $("about-modal").style.display = "none";
    renderHelpTab("versions");
    $("help-modal").style.display = "flex";
  });
  document.querySelectorAll("#help-tabs .filter-pill").forEach((b) => {
    b.addEventListener("click", () => renderHelpTab(b.dataset.helpTab));
  });

  $("btn-open-settings").addEventListener("click", () => ($("settings-modal").style.display = "flex"));
  $("btn-close-settings").addEventListener("click", () => ($("settings-modal").style.display = "none"));
  $("toggle-pokeball-sprites")?.addEventListener("change", (e) => {
    applyPokeballSprites(e.target.checked);
    showToast(e.target.checked ? "Floating Pokéball sprites enabled!" : "Floating Pokéball sprites disabled.");
  });
  document.querySelectorAll(".theme-option").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyTheme(btn.dataset.themeChoice);
      $("settings-modal").style.display = "none";
      showToast(`Theme switched to ${btn.textContent.trim()}!`);
    });
  });

  // Clear default "0" on focus if user hasn't entered a non-zero number
  document.querySelectorAll(".cost-input").forEach((inp) => {
    inp.addEventListener("focus", () => {
      if (inp.value === "0" || inp.value === "0.00") {
        inp.value = "";
      }
    });
  });

  // Excel Import Modal
  let lastEbayItems = [];
  if ($("btn-open-ebay")) {
    $("btn-open-ebay").addEventListener("click", () => ($("ebay-modal").style.display = "flex"));
    $("btn-close-ebay").addEventListener("click", () => ($("ebay-modal").style.display = "none"));
    $("btn-run-ebay-import").addEventListener("click", async () => {
      const f = $("ebay-csv-file").files[0];
      if (!f) { showToast("Choose an eBay Paid & Shipped CSV first."); return; }
      const btn = $("btn-run-ebay-import");
      btn.disabled = true;
      btn.textContent = "Importing...";
      try {
        const fd = new FormData();
        fd.append("file", f);
        fd.append("match_cards", "true");
        const res = await apiJson("/api/ebay/import-sales", { method: "POST", body: fd });
        lastEbayItems = res.items || [];
        $("btn-download-ebay-bookkeeping").style.display = lastEbayItems.length ? "inline-flex" : "none";
        renderEbayPreviewBox($("ebay-import-summary"), res, () => {
          if (state.currentView === "view-home") loadHome(false, "preserve");
        });
      } catch (err) {
        showToast(`eBay import failed: ${err.message}`);
      } finally {
        if ($("ebay-csv-file")) $("ebay-csv-file").value = "";
        btn.disabled = false;
        btn.textContent = "🧾 Import & Match Sales";
      }
    });
    $("btn-download-ebay-bookkeeping").addEventListener("click", () => {
      if (!lastEbayItems.length) return;
      const hdr = ["Sale Date", "Order Number", "Item Number", "Item Title", "Qty", "Sold For", "Shipping Collected", "eBay Tax Collected"];
      const rows = lastEbayItems.map((x) => [
        x.sale_date, x.order_number, x.item_number, `"${(x.item_title || "").replace(/"/g, '""')}"`,
        x.quantity, x.sold_for.toFixed(2), x.shipping_collected.toFixed(2), x.ebay_tax.toFixed(2),
      ].join(","));
      const blob = new Blob([[hdr.join(","), ...rows].join("\n")], { type: "text/csv" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `ebay_bookkeeping_clean_${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
    });
  }

  $("btn-open-import").addEventListener("click", () => {
    $("import-excel-form").reset();
    $("import-modal").style.display = "flex";
  });
  $("btn-close-import").addEventListener("click", () => ($("import-modal").style.display = "none"));
  $("btn-cancel-import").addEventListener("click", () => ($("import-modal").style.display = "none"));

  $("import-excel-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("import-file").files[0];
    if (!file) return;
    const btn = $("btn-submit-import");
    btn.disabled = true;
    btn.textContent = "Importing...";
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("fanatics_company", $("import-fanatics-company").value);
      const res = await apiJson("/api/import-excel", { method: "POST", body: fd });
      $("import-modal").style.display = "none";
      showToast(res.message);
      loadHome();
    } catch (err) {
      showToast(`Import failed: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "Import Submissions";
    }
  });

  // Company picker in wizard
  document.querySelectorAll(".company-option").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".company-option").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      $("sub-company").value = btn.dataset.company;
      clearMissingCompanyError();
    });
  });

  $("btn-wizard-cancel").addEventListener("click", () => {
    if (state.wizardSubId) openSubmission(state.wizardSubId);
    else loadHome();
  });

  async function runBatchCertPull(targets, btnEl, defaultLabel) {
    btnEl.disabled = true;
    const snapshots = new Map();
    const pulledCards = [];
    for (const c of targets) {
      snapshots.set(c.id, {
        card_name: c.card_name || "",
        card_year: c.card_year || "",
        set_name: c.set_name || "",
        card_number: c.card_number || "",
        grade: c.grade || "",
        cert_front_image: c.cert_front_image || "",
        cert_back_image: c.cert_back_image || "",
        cert_url: c.cert_url || "",
      });
    }
    const allHaveZip = targets.length > 0 && targets.every((c) => Boolean((c.psa_images_zip_url || "").trim()));
    const res = await runBatchWithModal({
      title: allHaveZip ? "Fast-Pulling PSA Zip Scans" : "Pulling Cert Scans",
      items: targets,
      cancelLabel: "✕ Stop Pulling",
      batchSize: allHaveZip ? 12 : 1,
      workerFn: async (c, signal) => {
        try {
          const r = await apiJson(`/api/cards/${c.id}/fetch-cert`, {
            method: "POST",
            signal,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              cert_number: c.cert_number,
              background: false,
              win_x: Math.round(window.screenX || 0),
              win_y: Math.round(window.screenY || 0),
              win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
              win_h: Math.round(window.outerHeight || window.innerHeight || 800),
            }),
          });
          if (r.success) {
            pulledCards.push(c.id);
            return true;
          }
          return false;
        } catch {
          return false;
        }
      },
    });
    btnEl.disabled = false;
    btnEl.textContent = defaultLabel;
    if (res.cancelled && pulledCards.length > 0) {
      const choice = await askKeepOrDeleteOnStop({
        title: "⏹️ Cert Scan Stopped",
        message: `Stopped after ${res.done} cards (${pulledCards.length} scans/updates completed). Do you want to keep the pulled scans & card info, or delete/revert what was just pulled?`,
        keepLabel: `✅ Keep ${pulledCards.length} Completed`,
        deleteLabel: "🗑️ Delete Pulled Data",
      });
      if (choice === "delete") {
        for (const cid of pulledCards) {
          const snap = snapshots.get(cid);
          if (snap) {
            try {
              await apiJson(`/api/cards/${cid}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(snap),
              });
            } catch (_) {}
          }
        }
        showToast(`Stopped and reverted ${pulledCards.length} pulled cert scan${pulledCards.length === 1 ? "" : "s"}.`);
      } else {
        showToast(`Stopped after ${res.done} cards — kept ${pulledCards.length} pulled scan${pulledCards.length === 1 ? "" : "s"}.`);
      }
    } else {
      showToast(res.cancelled
        ? `Stopped after ${res.done} cards (0 pulled).`
        : `Finished ${targets.length} cards: pulled HQ data/scans for ${res.successCount}!`);
    }
    openSubmission(state.currentSubId, false, "preserve");
  }

  $("btn-force-repull-all-certs").addEventListener("click", async () => {
    if (!state.currentSubId) return;
    const allWithCert = (state.currentSubCards || []).filter((c) => Boolean((c.cert_number || "").trim()));
    if (!allWithCert.length) {
      showToast("No cards in this submission have a Cert # yet.");
      return;
    }
    if (!confirm(`Re-pull and overwrite cert scans & metadata for ALL ${allWithCert.length} cards with Cert #s? This may take a minute.`)) {
      return;
    }
    await runBatchCertPull(allWithCert, $("btn-force-repull-all-certs"), "🔁 Overwrite All Cert Scans");
  });

  if ($("btn-pull-all-values")) {
    $("btn-pull-all-values").addEventListener("click", async () => {
      const sub = state.currentSubData;
      if (!sub || !sub.cards || !sub.cards.length) {
        showToast("No cards in this submission yet.");
        return;
      }
      const targets = sub.cards;
      if (!confirm(`Pull fresh Market Values (TCGplayer Raw & Graded Comps) and missing card images for all ${targets.length} card${targets.length === 1 ? "" : "s"} in this submission?`)) {
        return;
      }
      const btn = $("btn-pull-all-values");
      const origTxt = btn.textContent;
      btn.disabled = true;
      const res = await runBatchWithModal({
        title: "Pulling Market Values",
        items: targets,
        cancelLabel: "✕ Stop Pulling",
        batchSize: 8,
        workerFn: async (c, signal) => {
          try {
            const r = await apiJson(`/api/cards/${c.id}/fetch-value`, { method: "POST", signal });
            return Boolean(r.success && (r.price != null || r.raw_price != null));
          } catch {
            return false;
          }
        },
      });
      btn.disabled = false;
      btn.textContent = origTxt;
      showToast(res.cancelled
        ? `Stopped after ${res.done} cards (updated ${res.successCount}).`
        : `Updated Market Value for ${res.successCount} of ${targets.length} cards.`);
      openSubmission(state.currentSubId, false, "preserve");
    });
  }

  $("btn-pull-missing-certs").addEventListener("click", async () => {
    if (!state.currentSubId) return;
    let targets = (state.currentSubCards || []).filter(
      (c) => (c.cert_number && (!c.cert_front_image || !c.card_year || !c.set_name || !c.card_number))
        || (!c.cert_number && (c.cert_front_image || c.raw_front_image))
    );
    if (!targets.length) {
      const allWithCert = (state.currentSubCards || []).filter((c) => Boolean((c.cert_number || "").trim()));
      if (!allWithCert.length) {
        showToast("No cards in this submission have a Cert # yet.");
        return;
      }
      if (!confirm(`All ${allWithCert.length} cards already have scans. Re-pull and overwrite ALL existing cert scans with high-res versions?`)) {
        return;
      }
      targets = allWithCert;
    }
    await runBatchCertPull(targets, $("btn-pull-missing-certs"), "✨ Pull Missing Scans & Info");
  });

  // Home Submission Card Outline Colors Modal
  const syncColorDisableState = () => {
    const pairs = [
      ["color-sub-completed", "no-outline-completed"],
      ["color-sub-partial", "no-outline-partial"],
      ["color-sub-grading", "no-outline-grading"],
      ["color-sub-notshipped", "no-outline-notshipped"],
    ];
    pairs.forEach(([cId, cbId]) => {
      if ($(cId) && $(cbId)) {
        $(cId).disabled = $(cbId).checked;
        $(cId).style.opacity = $(cbId).checked ? "0.35" : "1";
      }
    });
  };
  ["no-outline-completed", "no-outline-partial", "no-outline-grading", "no-outline-notshipped"].forEach((id) => {
    if ($(id)) $(id).addEventListener("change", syncColorDisableState);
  });
  $("btn-sub-colors").addEventListener("click", () => {
    const c = getSubBorderColors();
    $("color-sub-completed").value = c.completed;
    $("color-sub-partial").value = c.partial;
    if ($("color-sub-grading")) $("color-sub-grading").value = c.inGrading;
    if ($("color-sub-notshipped")) $("color-sub-notshipped").value = c.notShipped;
    if ($("no-outline-completed")) $("no-outline-completed").checked = c.noCompleted;
    if ($("no-outline-partial")) $("no-outline-partial").checked = c.noPartial;
    if ($("no-outline-grading")) $("no-outline-grading").checked = c.noInGrading;
    if ($("no-outline-notshipped")) $("no-outline-notshipped").checked = c.noNotShipped;
    syncColorDisableState();
    applyCardOpacity(localStorage.getItem("tcg_card_opacity") || "100");
    $("sub-colors-modal").style.display = "flex";
  });
  $("btn-close-sub-colors").addEventListener("click", () => ($("sub-colors-modal").style.display = "none"));
  $("card-opacity-slider")?.addEventListener("input", (e) => applyCardOpacity(e.target.value));
  $("btn-save-sub-colors").addEventListener("click", () => {
    saveSubBorderColors({
      completed: $("color-sub-completed").value,
      partial: $("color-sub-partial").value,
      inGrading: $("color-sub-grading") ? $("color-sub-grading").value : "#3b82f6",
      notShipped: $("color-sub-notshipped") ? $("color-sub-notshipped").value : "#a855f7",
      noCompleted: Boolean($("no-outline-completed")?.checked),
      noPartial: Boolean($("no-outline-partial")?.checked),
      noInGrading: Boolean($("no-outline-grading")?.checked),
      noNotShipped: Boolean($("no-outline-notshipped")?.checked),
    });
    $("sub-colors-modal").style.display = "none";
    showToast("Submission card outline settings updated!");
    loadHome(false, "preserve");
  });
  $("btn-reset-sub-colors").addEventListener("click", () => {
    saveSubBorderColors({
      completed: "#10b981", partial: "#f59e0b", inGrading: "#3b82f6", notShipped: "#a855f7",
      noCompleted: false, noPartial: false, noInGrading: false, noNotShipped: false,
    });
    $("color-sub-completed").value = "#10b981";
    $("color-sub-partial").value = "#f59e0b";
    if ($("color-sub-grading")) $("color-sub-grading").value = "#3b82f6";
    if ($("color-sub-notshipped")) $("color-sub-notshipped").value = "#a855f7";
    ["no-outline-completed", "no-outline-partial", "no-outline-grading", "no-outline-notshipped"].forEach((id) => {
      if ($(id)) $(id).checked = false;
    });
    syncColorDisableState();
    applyCardOpacity(100);
    $("sub-colors-modal").style.display = "none";
    showToast("Reset outline colors & opacity to defaults!");
    loadHome(false, "preserve");
  });

  let lastWizEbayItems = [];
  let queuedWizardPhotos = [];
  let queuedWizardPairs = [];
  let queuedWizardUrls = [];

  function clearWizardPhotoQueue() {
    queuedWizardUrls.forEach((u) => { try { URL.revokeObjectURL(u); } catch (_) {} });
    queuedWizardUrls = [];
    queuedWizardPhotos = [];
    queuedWizardPairs = [];
    if ($("wiz-photo-files")) $("wiz-photo-files").value = "";
    if ($("wiz-photo-drop-hint")) $("wiz-photo-drop-hint").textContent = "📷 Drag & drop front/back card photos here (sequential order), or click to select multiple";
    if ($("wiz-photo-preview-grid")) {
      $("wiz-photo-preview-grid").innerHTML = "";
      $("wiz-photo-preview-grid").style.display = "none";
    }
    if ($("btn-wiz-clear-photos")) $("btn-wiz-clear-photos").style.display = "none";
    updateWizardPhotoSummary();
  }
  window.clearWizardPhotoQueue = clearWizardPhotoQueue;

  function renderWizardPhotoPreview() {
    const grid = $("wiz-photo-preview-grid");
    const clrBtn = $("btn-wiz-clear-photos");
    if (!grid) return;
    if (!queuedWizardPairs.length) {
      grid.innerHTML = "";
      grid.style.display = "none";
      if (clrBtn) clrBtn.style.display = "none";
      return;
    }
    grid.style.display = "grid";
    if (clrBtn) clrBtn.style.display = "inline-flex";
    grid.innerHTML = "";
    queuedWizardPairs.forEach((p, idx) => {
      const card = document.createElement("div");
      card.className = "wiz-photo-pair-card";
      const frontUrl = queuedWizardUrls[p.front_index] || "";
      const backUrl = p.back_index !== null && p.back_index !== undefined ? queuedWizardUrls[p.back_index] : "";
      card.innerHTML = `
        <div class="wiz-photo-pair-head">
          <span>Card #${idx + 1} <span class="pill" style="font-size:9.5px;padding:1px 6px;">${p.is_slab ? "SLAB" : "RAW"}</span></span>
          <div style="display:flex;gap:4px;">
            ${backUrl ? `<button type="button" class="btn btn-ghost btn-sm" style="padding:1px 6px;font-size:10.5px;" data-act="swap" title="Swap Front & Back">⇄</button>` : ""}
            ${backUrl ? `<button type="button" class="btn btn-ghost btn-sm" style="padding:1px 6px;font-size:10.5px;" data-act="split" title="Split into 2 Front-Only cards">✂️</button>` : ""}
            <button type="button" class="btn btn-ghost btn-sm" style="padding:1px 6px;font-size:10.5px;" data-act="remove" title="Remove card">✕</button>
          </div>
        </div>
        <div class="wiz-photo-pair-thumbs">
          <div class="wiz-photo-thumb-slot">
            <img src="${frontUrl}" alt="Front" />
            <span class="wiz-photo-slot-tag">FRONT</span>
          </div>
          <div class="wiz-photo-thumb-slot">
            ${backUrl ? `<img src="${backUrl}" alt="Back" /><span class="wiz-photo-slot-tag">BACK</span>` : `<span>Front-Only</span>`}
          </div>
        </div>
      `;
      card.querySelector('[data-act="swap"]')?.addEventListener("click", () => {
        const tmp = p.front_index;
        p.front_index = p.back_index;
        p.back_index = tmp;
        renderWizardPhotoPreview();
      });
      card.querySelector('[data-act="split"]')?.addEventListener("click", () => {
        const bIdx = p.back_index;
        p.back_index = null;
        queuedWizardPairs.splice(idx + 1, 0, { front_index: bIdx, back_index: null });
        renderWizardPhotoPreview();
        updateWizardPhotoSummary();
      });
      card.querySelector('[data-act="remove"]')?.addEventListener("click", () => {
        queuedWizardPairs.splice(idx, 1);
        renderWizardPhotoPreview();
        updateWizardPhotoSummary();
      });
      grid.appendChild(card);
    });
  }

  function updateWizardPhotoSummary() {
    const sumEl = $("wiz-photo-queue-summary");
    const btn = $("btn-wiz-import-photos");
    if (!queuedWizardPhotos.length || !queuedWizardPairs.length) {
      if (sumEl) sumEl.textContent = "No photos queued yet";
      if (btn) btn.disabled = true;
      return;
    }
    const pairCnt = queuedWizardPairs.filter((p) => p.back_index !== null && p.back_index !== undefined).length;
    const frontOnlyCnt = queuedWizardPairs.length - pairCnt;
    const parts = [];
    if (pairCnt) parts.push(`${pairCnt} Front+Back`);
    if (frontOnlyCnt) parts.push(`${frontOnlyCnt} Front-Only`);
    if (sumEl) sumEl.textContent = `${queuedWizardPhotos.length} photo${queuedWizardPhotos.length === 1 ? "" : "s"} → ${queuedWizardPairs.length} card${queuedWizardPairs.length === 1 ? "" : "s"} (${parts.join(", ")})`;
    if (btn) btn.disabled = false;
  }

  async function reclassifyWizardPhotoQueue() {
    if (!queuedWizardPhotos.length) {
      queuedWizardPairs = [];
      renderWizardPhotoPreview();
      updateWizardPhotoSummary();
      return;
    }
    const mode = $("wiz-photo-pair-mode")?.value || "pair";
    const cardType = $("wiz-photo-card-type")?.value || "auto";
    if ($("wiz-photo-queue-summary")) $("wiz-photo-queue-summary").textContent = `Analyzing ${queuedWizardPhotos.length} photos...`;
    try {
      const clsFd = new FormData();
      clsFd.append("mode", mode);
      clsFd.append("card_type", cardType);
      for (const f of queuedWizardPhotos) clsFd.append("files", f);
      const clsRes = await apiJson("/api/classify-photo-sequence", { method: "POST", body: clsFd });
      queuedWizardPairs = clsRes.pairs || [];
    } catch (_) {
      queuedWizardPairs = [];
      if (mode === "front_only") {
        queuedWizardPhotos.forEach((_, i) => queuedWizardPairs.push({ front_index: i, back_index: null }));
      } else {
        for (let i = 0; i < queuedWizardPhotos.length; i += 2) {
          queuedWizardPairs.push({ front_index: i, back_index: i + 1 < queuedWizardPhotos.length ? i + 1 : null });
        }
      }
    }
    renderWizardPhotoPreview();
    updateWizardPhotoSummary();
  }

  async function queueWizardPhotos(fileList, append = true) {
    const imgs = Array.from(fileList || []).filter((f) => (f.type || "").startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(f.name || ""));
    if (!imgs.length) return;
    if (!append) clearWizardPhotoQueue();
    for (const f of imgs) {
      queuedWizardPhotos.push(f);
      queuedWizardUrls.push(URL.createObjectURL(f));
    }
    if ($("wiz-photo-drop-hint")) {
      $("wiz-photo-drop-hint").textContent = `✅ ${queuedWizardPhotos.length} photo${queuedWizardPhotos.length === 1 ? "" : "s"} queued — drop or Ctrl+click more, or review cards below`;
    }
    await reclassifyWizardPhotoQueue();
  }
  window.queueWizardPhotos = queueWizardPhotos;

  async function detectFileImportType(file) {
    const name = (file?.name || "").toLowerCase();
    if (name.endsWith(".csv") || name.endsWith(".tsv") || name.endsWith(".txt")) {
      try {
        const head = await file.slice(0, 4096).text();
        if ((head.includes("Order Number") && head.includes("Item Title") && head.includes("Sold For")) || (head.includes("Listing title") && head.includes("eBay item ID") && head.includes("Net sales"))) {
          return { kind: "ebay", company: "" };
        }
        if (head.toLowerCase().includes("card name") && head.toLowerCase().includes("collector number")) {
          const compMatch = head.match(/\b(CGC|PSA|Beckett|BGS|TAG)\b/i);
          let comp = compMatch ? compMatch[1].toUpperCase() : "";
          if (comp === "BGS") comp = "Beckett";
          return { kind: "submission", company: comp };
        }
        if (head.toLowerCase().includes("psa copy") || head.toLowerCase().includes("psa submission") || head.includes("CertNumber")) {
          return { kind: "submission", company: "PSA" };
        }
      } catch (_) {}
    }
    if (name.endsWith(".pdf")) {
      try {
        const buf = await file.slice(0, 16384).text();
        if (buf.toLowerCase().includes("psa") || name.includes("psa")) return { kind: "submission", company: "PSA" };
        if (buf.toLowerCase().includes("beckett") || name.includes("beckett") || name.includes("bgs")) return { kind: "submission", company: "Beckett" };
      } catch (_) {}
    }
    if (name.includes("psa")) return { kind: "submission", company: "PSA" };
    if (name.includes("beckett") || name.includes("bgs")) return { kind: "submission", company: "Beckett" };
    if (name.includes("cgc")) return { kind: "submission", company: "CGC" };
    if (name.includes("tag")) return { kind: "submission", company: "TAG" };
    return { kind: "submission", company: "" };
  }

  async function runUnifiedWizardFileImport(fileOverride = null) {
    const fileEl = $("wiz-cert-doc-file");
    const file = fileOverride || fileEl?.files[0];
    if (!file) {
      showToast("Drop or choose a file (PDF, CSV, TXT, Excel, Word, or Screenshot) first.");
      return;
    }
    if ($("wiz-unified-drop-hint")) $("wiz-unified-drop-hint").textContent = `📄 Selected: ${file.name}`;
    const detected = await detectFileImportType(file);
    if (detected.kind === "ebay") {
      const btn = $("btn-wiz-create-from-certs");
      if (btn) { btn.disabled = true; btn.textContent = "Importing eBay Sales..."; }
      try {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("match_cards", "true");
        const res = await apiJson("/api/ebay/import-sales", { method: "POST", body: fd });
        lastWizEbayItems = res.items || [];
        if ($("btn-wiz-ebay-bookkeeping")) $("btn-wiz-ebay-bookkeeping").style.display = lastWizEbayItems.length ? "inline-flex" : "none";
        openEbayReviewModal(res, (cRes) => {
          if (cRes.created_submission_id) openSubmission(cRes.created_submission_id);
          else loadHome(false, "preserve");
        });
      } catch (err) {
        showToast(`eBay import failed: ${err.message}`);
      } finally {
        if (fileEl) fileEl.value = "";
        if (btn) { btn.disabled = false; btn.textContent = "⚡ Import & Auto-Detect"; }
      }
      return;
    }

    let company = $("sub-company").value.trim();
    if (!company && detected.company) {
      company = detected.company;
      $("sub-company").value = company;
      document.querySelectorAll(".company-option").forEach((b) => b.classList.toggle("active", b.dataset.company === company));
    }
    if (!company) {
      window._pendingUnifiedFile = file;
      showMissingCompanyError();
      showToast("Select a Grading Company (PSA, CGC, Beckett, or TAG) at the top, then click Import!");
      return;
    }
    window._pendingUnifiedFile = null;

    const btn = $("btn-wiz-create-from-certs");
    if (btn) { btn.disabled = true; btn.textContent = "Importing..."; }
    let importCancelled = false;
    let activeImportSubId = null;
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("title", $("sub-title").value.trim());
      fd.append("company", company);
      fd.append("submitted_date", $("sub-date").value);
      fd.append("not_shipped", $("sub-not-shipped")?.checked ? "true" : "false");
      const chChecked = Array.from(document.querySelectorAll(".wiz-channel-cb:checked")).map((cb) => cb.value);
      fd.append("submit_channel", chChecked.join(" / "));
      fd.append("language", $("sub-default-language")?.value || "");

      const initRes = await apiJson("/api/submissions/smart-import", { method: "POST", body: fd });
      activeImportSubId = initRes.submission_id;
      const createdCards = (initRes.cards || []).filter((c) => c.cert_number);
      const autoPull = Boolean($("wiz-auto-pull-certs")?.checked);
      let pulled = 0;

      if (autoPull && createdCards.length) {
        const allZip = createdCards.every((c) => Boolean((c.psa_images_zip_url || "").trim()));
        const bRes = await runBatchWithModal({
          title: `Importing ${initRes.format_detected}`,
          items: createdCards,
          cancelLabel: "✕ Stop Import",
          batchSize: allZip ? 12 : 1,
          workerFn: async (item, signal) => {
            try {
              const cRes = await apiJson(`/api/cards/${item.id}/fetch-cert`, {
                method: "POST",
                signal,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  cert_number: item.cert_number,
                  background: false,
                  win_x: Math.round(window.screenX || 0),
                  win_y: Math.round(window.screenY || 0),
                  win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
                  win_h: Math.round(window.outerHeight || window.innerHeight || 800),
                }),
              });
              return Boolean(cRes.success || (cRes.card && cRes.card.card_name && !cRes.card.card_name.includes("Cert #")));
            } catch {
              return false;
            }
          },
        });
        pulled = bRes.successCount;
        if (bRes.cancelled) {
          const choice = await askKeepOrDeleteOnStop({
            title: "⏹️ Import Stopped",
            message: `Import stopped after ${bRes.done} of ${createdCards.length} cards (${pulled} cert scans pulled). Do you want to keep the imported submission and completed data, or delete all imported data?`,
            keepLabel: "✅ Keep Imported Data",
            deleteLabel: "🗑️ Delete All Imported Data",
          });
          if (choice === "delete") {
            importCancelled = true;
            if (activeImportSubId) {
              try { await apiJson(`/api/submissions/${activeImportSubId}`, { method: "DELETE" }); } catch (_) {}
              activeImportSubId = null;
            }
            showToast("Import stopped and all imported data deleted.");
            loadHome();
          } else {
            showToast(`Import stopped — kept ${initRes.total} cards (${pulled} scans pulled).`);
            openSubmission(initRes.submission_id);
            importCancelled = true;
          }
        }
      }

      if (!importCancelled) {
        showToast(`Imported ${initRes.total} cards via ${initRes.format_detected}${autoPull ? ` (pulled ${pulled} scans)` : ""}.`);
        openSubmission(initRes.submission_id);
      }
    } catch (err) {
      if ($("import-progress-modal")) $("import-progress-modal").style.display = "none";
      showToast(`Import failed: ${err.message}`);
    } finally {
      if (fileEl) fileEl.value = "";
      if (btn) { btn.disabled = false; btn.textContent = "⚡ Import & Auto-Detect"; }
    }
  }
  window.runUnifiedWizardFileImport = runUnifiedWizardFileImport;

  if ($("btn-wiz-create-from-certs")) {
    $("btn-wiz-create-from-certs").addEventListener("click", () => {
      runUnifiedWizardFileImport(window._pendingUnifiedFile || null);
    });
  }
  if ($("wiz-cert-doc-file")) {
    $("wiz-cert-doc-file").addEventListener("change", () => {
      const f = $("wiz-cert-doc-file").files[0];
      if (f) {
        window._pendingUnifiedFile = f;
        if ($("wiz-unified-drop-hint")) $("wiz-unified-drop-hint").textContent = `📄 Selected: ${f.name}`;
      }
    });
  }
  if ($("wiz-unified-dropzone")) {
    const dz = $("wiz-unified-dropzone");
    dz.addEventListener("drop", async (e) => {
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length) {
        const f = files[0];
        window._pendingUnifiedFile = f;
        if ($("wiz-unified-drop-hint")) {
          $("wiz-unified-drop-hint").textContent = `📄 Ready: ${f.name} — enter details/options above, then click Import & Auto-Detect`;
        }
        try {
          const detected = await detectFileImportType(f);
          if (detected.company && !$("sub-company").value.trim()) {
            $("sub-company").value = detected.company;
            document.querySelectorAll(".company-option").forEach((b) => b.classList.toggle("active", b.dataset.company === detected.company));
          }
        } catch (_) {}
        showToast(`Staged ${f.name} — fill in details & options, then click Import & Auto-Detect!`);
      }
    });
  }
  if ($("btn-wiz-ebay-bookkeeping")) {
    $("btn-wiz-ebay-bookkeeping").addEventListener("click", () => downloadCleanEbayBookkeepingCsv(lastWizEbayItems));
  }

  if ($("wiz-photo-files")) {
    $("wiz-photo-files").addEventListener("change", () => {
      queueWizardPhotos($("wiz-photo-files").files, true);
      $("wiz-photo-files").value = "";
    });
  }
  if ($("wiz-photo-dropzone")) {
    $("wiz-photo-dropzone").addEventListener("drop", (e) => {
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length) queueWizardPhotos(files, true);
    });
  }
  $("wiz-photo-pair-mode")?.addEventListener("change", reclassifyWizardPhotoQueue);
  $("wiz-photo-card-type")?.addEventListener("change", reclassifyWizardPhotoQueue);
  $("btn-wiz-clear-photos")?.addEventListener("click", clearWizardPhotoQueue);

  $("btn-wiz-import-photos")?.addEventListener("click", async () => {
    const existingSubId = state.wizardSubId;
    const company = existingSubId
      ? (state.wizardSubCompany || $("sub-company").value.trim() || "PSA")
      : $("sub-company").value.trim();
    if (!existingSubId && !company) {
      showMissingCompanyError();
      showToast("Please select a Grading Company (PSA, CGC, Beckett, or TAG) at the top first!");
      return;
    }
    if (!queuedWizardPhotos.length) {
      showToast("Drop or select card photos first.");
      return;
    }
    const btn = $("btn-wiz-import-photos");
    btn.disabled = true;
    const cardTypeChoice = $("wiz-photo-card-type")?.value || "auto";
    const pairs = (queuedWizardPairs || []).map((p) => ({
      front: queuedWizardPhotos[p.front_index],
      back: p.back_index !== null && p.back_index !== undefined ? queuedWizardPhotos[p.back_index] : null,
      is_slab: cardTypeChoice === "slab" ? true : (cardTypeChoice === "raw" ? false : Boolean(p.is_slab)),
    })).filter((p) => p.front);
    if (!pairs.length) {
      btn.disabled = false;
      showToast("No card photos queued.");
      return;
    }
    btn.textContent = existingSubId ? "Adding Cards..." : "Creating Submission...";
    let createdSubId = existingSubId || null;
    try {
      if (!createdSubId) {
        const chChecked = Array.from(document.querySelectorAll(".wiz-channel-cb:checked")).map((cb) => cb.value);
        const subTitle = $("sub-title").value.trim() || `${company} Photo Sub • ${new Date().toLocaleDateString()}`;
        const sub = await apiJson("/api/submissions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            company,
            title: subTitle,
            submission_number: $("sub-number").value.trim(),
            submitted_date: $("sub-date").value,
            grading_started_date: $("sub-grading-started")?.value || "",
            grading_finished_date: $("sub-grading-finished")?.value || "",
            status: $("sub-not-shipped")?.checked ? "Not Shipped" : "In Grading",
            submit_channel: chChecked.join(" / "),
            notes: $("sub-notes").value.trim() || `Imported from ${queuedWizardPhotos.length} photos`,
          }),
        });
        createdSubId = sub.id;
      }
      const defaultLang = $("sub-default-language")?.value || "";
      const indexedPairs = pairs.map((p, idx) => ({ ...p, idx: idx + 1 }));

      const bRes = await runBatchWithModal({
        title: `Importing & Scanning ${pairs.length} Card${pairs.length === 1 ? "" : "s"}`,
        items: indexedPairs,
        cancelLabel: "✕ Stop Import",
        batchSize: 3,
        workerFn: async (item, signal) => {
          try {
            const fd = new FormData();
            fd.append("card_name", `Card #${item.idx}`);
            if (defaultLang) fd.append("language", defaultLang);
            fd.append("photo_target", item.is_slab ? "slab" : "raw");
            fd.append("raw_front", item.front);
            if (item.back) fd.append("raw_back", item.back);
            const created = await apiJson(`/api/submissions/${createdSubId}/cards`, {
              method: "POST",
              body: fd,
              signal,
            });
            if (created?.id) {
              try {
                await apiJson(`/api/cards/${created.id}/scan-image`, { method: "POST", signal });
              } catch (_) {}
            }
            return Boolean(created?.id);
          } catch {
            return false;
          }
        },
      });

      clearWizardPhotoQueue();
      if (bRes.cancelled) {
        showToast(`Stopped after ${bRes.successCount} of ${pairs.length} cards.`);
      } else {
        showToast(`Imported & scanned ${bRes.successCount} card${bRes.successCount === 1 ? "" : "s"}!`);
      }
      openSubmission(createdSubId);
    } catch (err) {
      if ($("import-progress-modal")) $("import-progress-modal").style.display = "none";
      showToast(`Photo import failed: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "📸 Import Photos & Scan Cards";
    }
  });

  $("wizard-step-1").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!$("sub-company").value.trim()) {
      showMissingCompanyError();
      showToast("Please select a Grading Company (PSA, CGC, or Beckett) at the top first!");
      return;
    }
    const chChecked = Array.from(document.querySelectorAll(".wiz-channel-cb:checked")).map((cb) => cb.value);
    const payload = {
      company: $("sub-company").value,
      title: $("sub-title").value.trim(),
      submission_number: $("sub-number").value.trim(),
      submitted_date: $("sub-date").value,
      grading_started_date: $("sub-grading-started")?.value || "",
      grading_finished_date: $("sub-grading-finished")?.value || "",
      status: $("sub-not-shipped")?.checked ? "Not Shipped" : "In Grading",
      submit_channel: chChecked.join(" / "),
      notes: $("sub-notes").value.trim(),
    };
    const sub = await apiJson("/api/submissions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.wizardSubId = sub.id;
    state.wizardCardsAdded = 0;
    $("wizard-step-1").style.display = "none";
    $("wizard-step-2").style.display = "block";
    $("wizard-subtitle").textContent = "Step 2: Add TCG cards and photos to your submission";
    $("wizard-sub-badge").textContent = sub.company;
    $("wizard-sub-badge").className = `badge badge-${sub.company}`;
    $("wizard-sub-name").textContent = sub.title;
    $("wizard-cards-added-pill").textContent = "0 cards added";
    $("btn-wiz-finish-only").style.display = "none";
    resetWizardCardForm();
  });

  bindImagePreview("wiz-raw-front", "wiz-preview-front");
  bindImagePreview("wiz-raw-back", "wiz-preview-back");

  $("wizard-card-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cname = $("wiz-card-name").value.trim();
    const flink = $("wiz-fanatics-url").value.trim();
    const cnum = $("wiz-cert-num").value.trim();
    if (!cname && !flink && !cnum) {
      showToast("Enter a Card Name, Graded Card Link, or Cert #.");
      $("wiz-card-name").focus();
      return;
    }
    const action = e.submitter?.dataset?.action || "finish";
    const fd = new FormData();
    fd.append("card_name", $("wiz-card-name").value.trim());
    fd.append("card_year", $("wiz-card-year").value.trim());
    fd.append("set_name", $("wiz-set-name").value.trim());
    fd.append("card_number", $("wiz-card-number").value.trim());
    if ($("sub-default-language")?.value) fd.append("language", $("sub-default-language").value);
    fd.append("fanatics_url", $("wiz-fanatics-url").value.trim());
    fd.append("acquisition_cost", $("wiz-acq-cost").value || "0");
    fd.append("grading_cost", $("wiz-grade-cost").value || "0");
    fd.append("shipping_cost", $("wiz-ship-cost").value || "0");
    fd.append("cert_number", $("wiz-cert-num").value.trim());
    if ($("wiz-pred-overall")) fd.append("pred_overall", $("wiz-pred-overall").value.trim());
    fd.append("pred_corners", $("wiz-pred-corners").value);
    fd.append("pred_edges", $("wiz-pred-edges").value);
    fd.append("pred_centering", $("wiz-pred-centering").value);
    fd.append("pred_surface", $("wiz-pred-surface").value);
    fd.append("notes", $("wiz-card-notes").value.trim());
    const qty = Math.max(1, Math.min(200, parseInt($("wiz-card-qty")?.value || "1", 10) || 1));
    fd.append("quantity", String(qty));

    const frontFile = $("wiz-raw-front").files[0];
    const backFile = $("wiz-raw-back").files[0];
    if (frontFile) fd.append("raw_front", frontFile);
    if (backFile) fd.append("raw_back", backFile);

    await apiJson(`/api/submissions/${state.wizardSubId}/cards`, {
      method: "POST",
      body: fd,
    });

    state.wizardCardsAdded += qty;
    $("wizard-cards-added-pill").textContent = `${state.wizardCardsAdded} card${state.wizardCardsAdded === 1 ? "" : "s"} added`;
    $("btn-wiz-finish-only").style.display = "inline-flex";
    showToast(qty > 1 ? `Added ${qty} copies to submission!` : "Card saved to submission!");

    if (action === "add-more") {
      resetWizardCardForm();
      $("wiz-card-name").focus();
    } else {
      openSubmission(state.wizardSubId);
    }
  });

  $("btn-wiz-finish-only").addEventListener("click", () => {
    openSubmission(state.wizardSubId);
  });

  $("detail-sub-status").addEventListener("change", async (e) => {
    await apiJson(`/api/submissions/${state.currentSubId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: e.target.value }),
    });
    showToast("Submission status updated.");
  });

  $("btn-sub-add-card").addEventListener("click", async () => {
    const sub = await apiJson(`/api/submissions/${state.currentSubId}`);
    state.wizardSubId = sub.id;
    state.wizardSubCompany = sub.company || "";
    if ($("sub-company")) $("sub-company").value = sub.company || "";
    document.querySelectorAll(".company-option").forEach((b) => b.classList.toggle("active", b.dataset.company === (sub.company || "")));
    state.wizardCardsAdded = sub.cards.length;
    $("wizard-title").textContent = "Add Cards to Submission";
    $("wizard-subtitle").textContent = "Add another TCG card to this submission";
    $("wizard-step-1").style.display = "none";
    $("wizard-step-2").style.display = "block";
    $("wizard-sub-badge").textContent = sub.company;
    $("wizard-sub-badge").className = `badge badge-${sub.company}`;
    $("wizard-sub-name").textContent = sub.title;
    $("wizard-cards-added-pill").textContent = `${sub.cards.length} cards in sub`;
    $("btn-wiz-finish-only").style.display = "inline-flex";
    resetWizardCardForm();
    switchView("view-wizard");
  });

  $("btn-sub-delete").addEventListener("click", async () => {
    if (!confirm("Delete this submission and all its cards/photos?")) return;
    await apiJson(`/api/submissions/${state.currentSubId}`, { method: "DELETE" });
    showToast("Submission deleted.");
    loadHome();
  });

  $("btn-card-back").addEventListener("click", async () => {
    if (state.cardFormDirty) {
      await saveCurrentCardChanges(true);
      showToast("Card saved.");
    }
    openSubmission(state.currentSubId, true, "restore");
  });

  $("btn-card-delete").addEventListener("click", async () => {
    if (!confirm("Delete this card?")) return;
    await apiJson(`/api/cards/${state.currentCardId}`, { method: "DELETE" });
    showToast("Card deleted.");
    openSubmission(state.currentSubId);
  });

  ["edit-acq-cost", "edit-grade-cost", "edit-ship-cost", "edit-sold-price", "edit-selling-fees", "edit-initial-graded-value", "edit-market-value"].forEach((id) => {
    $(id).addEventListener("input", updateComputedCardMetrics);
  });

  if ($("edit-pc-url")) {
    $("edit-pc-url").addEventListener("input", (e) => {
      const v = (e.target.value || "").trim();
      const lnk = $("link-pc-url");
      if (!lnk) return;
      if (v.startsWith("http://") || v.startsWith("https://")) {
        lnk.href = v;
        lnk.textContent = v.toLowerCase().includes("tcgplayer") ? "TCGplayer ↗" : "PriceCharting ↗";
        lnk.style.display = "inline-flex";
      } else {
        lnk.style.display = "none";
      }
    });
  }
  if ($("edit-status")) {
    $("edit-status").addEventListener("change", (e) => {
      if (e.target.value !== "Sold" && $("edit-sold-price").value !== "") {
        $("edit-sold-price").value = "";
        updateComputedCardMetrics();
      }
    });
  }

  $("edit-sold-price")?.addEventListener("input", () => {
    const raw = ($("edit-sold-price").value || "").trim();
    const num = parseFloat(raw);
    if (raw !== "" && !Number.isNaN(num) && num >= 0 && $("edit-status")) {
      $("edit-status").value = "Sold";
    }
  });

  $("edit-fanatics-url").addEventListener("input", (e) => {
    const val = e.target.value.trim();
    const link = $("link-fanatics");
    if (val) {
      link.href = val;
      link.textContent = detectLinkLabel(val);
      link.style.display = "inline-flex";
    } else {
      link.style.display = "none";
    }
    autoPromoteStatusIfGraded();
  });

  $("sub-card-search").addEventListener("input", applySubCardFilterAndSort);
  initMultiLangFilter("sub-lang-dropdown", "sub-lang-btn", "sub-lang-menu", state.subSelectedLanguages, applySubCardFilterAndSort);
  $("sub-card-sort").addEventListener("change", applySubCardFilterAndSort);

  $("btn-edit-sub-info").addEventListener("click", () => {
    const sub = state.currentSubData;
    if (!sub) return;
    $("edit-sub-title-input").value = sub.title || "";
    $("edit-sub-company-select").value = sub.company || "PSA";
    $("edit-sub-date-input").value = sub.submitted_date || "";
    $("edit-sub-number-input").value = sub.submission_number || "";
    $("edit-sub-status-select").value = sub.status || "In Grading";
    const chVal = (sub.submit_channel || "").toLowerCase();
    if ($("edit-sub-ch-fanatics")) $("edit-sub-ch-fanatics").checked = chVal.includes("fanatics");
    if ($("edit-sub-ch-gamestop")) $("edit-sub-ch-gamestop").checked = chVal.includes("gamestop");
    $("edit-sub-notes-input").value = sub.notes || "";
    $("edit-sub-modal").style.display = "flex";
  });
  document.querySelectorAll(".wiz-channel-cb").forEach((cb) => {
    cb.addEventListener("change", () => {
      if (cb.checked) document.querySelectorAll(".wiz-channel-cb").forEach((o) => { if (o !== cb) o.checked = false; });
    });
  });
  document.querySelectorAll(".edit-channel-cb").forEach((cb) => {
    cb.addEventListener("change", () => {
      if (cb.checked) document.querySelectorAll(".edit-channel-cb").forEach((o) => { if (o !== cb) o.checked = false; });
    });
  });
  $("btn-close-edit-sub").addEventListener("click", () => ($("edit-sub-modal").style.display = "none"));
  $("btn-cancel-edit-sub").addEventListener("click", () => ($("edit-sub-modal").style.display = "none"));
  $("edit-sub-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.currentSubId) return;
    const editCh = Array.from(document.querySelectorAll(".edit-channel-cb:checked")).map((cb) => cb.value).join(" / ");
    try {
      await apiJson(`/api/submissions/${state.currentSubId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: $("edit-sub-title-input").value.trim(),
          company: $("edit-sub-company-select").value,
          submitted_date: $("edit-sub-date-input").value,
          submission_number: $("edit-sub-number-input").value.trim(),
          status: $("edit-sub-status-select").value,
          submit_channel: editCh,
          notes: $("edit-sub-notes-input").value.trim(),
        }),
      });
      $("edit-sub-modal").style.display = "none";
      showToast("Submission details updated!");
      await openSubmission(state.currentSubId, false, "preserve");
    } catch (err) {
      showToast(`Could not save submission: ${err?.message || err}`);
    }
  });

  // Dedicated Grading Dates Modal (opened from top-right Grading Turnaround card)
  document.addEventListener("click", (ev) => {
    if (ev.target.closest("#btn-edit-grading-dates")) {
      const sub = state.currentSubData;
      if (!sub) return;
      if ($("gd-started-input")) $("gd-started-input").value = sub.grading_started_date || "";
      if ($("gd-finished-input")) $("gd-finished-input").value = sub.grading_finished_date || "";
      if ($("grading-dates-modal")) $("grading-dates-modal").style.display = "flex";
    }
  });
  $("btn-close-grading-dates")?.addEventListener("click", () => ($("grading-dates-modal").style.display = "none"));
  $("btn-cancel-grading-dates")?.addEventListener("click", () => ($("grading-dates-modal").style.display = "none"));
  $("btn-clear-grading-dates")?.addEventListener("click", () => {
    if ($("gd-started-input")) $("gd-started-input").value = "";
    if ($("gd-finished-input")) $("gd-finished-input").value = "";
  });
  $("grading-dates-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.currentSubId) return;
    try {
      await apiJson(`/api/submissions/${state.currentSubId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          grading_started_date: $("gd-started-input")?.value || "",
          grading_finished_date: $("gd-finished-input")?.value || "",
        }),
      });
      $("grading-dates-modal").style.display = "none";
      showToast("Grading turnaround dates updated!");
      await openSubmission(state.currentSubId, false, "preserve");
    } catch (err) {
      showToast(`Could not save grading dates: ${err?.message || err}`);
    }
  });

  $("btn-edit-sub-title").addEventListener("click", () => {
    if (!state.currentSubId) return;
    const titleEl = $("detail-sub-title");
    const curTitle = titleEl.textContent || "";
    activateInlineRename(titleEl, curTitle, async (newTitle) => {
      await apiJson(`/api/submissions/${state.currentSubId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newTitle }),
      });
      showToast("Submission renamed!");
    });
  });

  document.querySelectorAll("#sub-filter-pills .filter-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.subFilterMode = pill.dataset.filter || "all";
      document.querySelectorAll("#sub-filter-pills .filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
      applySubCardFilterAndSort();
    });
  });

  $("btn-toggle-bulk-mode").addEventListener("click", () => {
    state.bulkSelectMode = !state.bulkSelectMode;
    if (!state.bulkSelectMode) state.selectedCardIds.clear();
    updateBulkSelectionBar();
    applySubCardFilterAndSort();
  });

  $("btn-bulk-select-all").addEventListener("click", () => {
    document.querySelectorAll(".card-select-cb").forEach((cb) => {
      const cid = Number(cb.dataset.cardId);
      cb.checked = true;
      state.selectedCardIds.add(cid);
    });
    updateBulkSelectionBar();
  });

  $("btn-bulk-deselect-all")?.addEventListener("click", () => {
    document.querySelectorAll(".card-select-cb").forEach((cb) => {
      cb.checked = false;
    });
    state.selectedCardIds.clear();
    updateBulkSelectionBar();
  });

  $("btn-bulk-clear").addEventListener("click", () => {
    state.bulkSelectMode = false;
    state.selectedCardIds.clear();
    updateBulkSelectionBar();
    applySubCardFilterAndSort();
  });

  if ($("btn-bulk-edit")) {
    $("btn-bulk-edit").addEventListener("click", () => {
      const ids = Array.from(state.selectedCardIds);
      if (!ids.length) return;
      $("bulk-edit-title").textContent = `Bulk Edit ${ids.length} Selected Card${ids.length === 1 ? "" : "s"}`;
      $("bulk-edit-set").value = "";
      if ($("bulk-edit-language")) $("bulk-edit-language").value = "";
      $("bulk-edit-acq").value = "";
      $("bulk-edit-grade").value = "";
      $("bulk-edit-ship").value = "";
      $("bulk-edit-curated").value = "";
      $("bulk-edit-modal").style.display = "flex";
    });
    $("btn-close-bulk-edit").addEventListener("click", () => ($("bulk-edit-modal").style.display = "none"));
    $("btn-cancel-bulk-edit").addEventListener("click", () => ($("bulk-edit-modal").style.display = "none"));
    $("bulk-edit-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const ids = Array.from(state.selectedCardIds);
      if (!ids.length) return;
      const payload = { card_ids: ids };
      const setVal = $("bulk-edit-set").value.trim();
      const langVal = $("bulk-edit-language")?.value.trim() || "";
      const acqVal = $("bulk-edit-acq").value.trim();
      const grdVal = $("bulk-edit-grade").value.trim();
      const shpVal = $("bulk-edit-ship").value.trim();
      const curVal = $("bulk-edit-curated").value.trim();
      if (setVal !== "") payload.set_name = setVal;
      if (langVal !== "") payload.language = langVal;
      if (acqVal !== "") payload.acquisition_cost = Number(acqVal);
      if (grdVal !== "") payload.grading_cost = Number(grdVal);
      if (shpVal !== "") payload.shipping_cost = Number(shpVal);
      if (curVal !== "") payload.curated_date = curVal;
      const res = await apiJson("/api/cards/bulk-edit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      $("bulk-edit-modal").style.display = "none";
      state.selectedCardIds.clear();
      showToast(`Updated ${res.updated_count} card${res.updated_count === 1 ? "" : "s"}!`);
      openSubmission(state.currentSubId, false, "preserve");
    });
  }

  if ($("btn-bulk-status")) {
    $("btn-bulk-status").addEventListener("click", async () => {
      const ids = Array.from(state.selectedCardIds);
      if (!ids.length) return;
      const newSt = $("bulk-status-select")?.value || "Not Submitted";
      const res = await apiJson("/api/cards/bulk-status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ card_ids: ids, status: newSt }),
      });
      state.selectedCardIds.clear();
      showToast(`Updated ${res.updated_count} card${res.updated_count === 1 ? "" : "s"} to "${newSt}"!`);
      openSubmission(state.currentSubId, false, "preserve");
    });
  }

  $("btn-bulk-duplicate").addEventListener("click", async () => {
    const ids = Array.from(state.selectedCardIds);
    if (!ids.length) return;
    const res = await apiJson("/api/cards/bulk-duplicate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ card_ids: ids, copies: 1 }),
    });
    state.selectedCardIds.clear();
    showToast(`Duplicated ${res.duplicated_count} card${res.duplicated_count === 1 ? "" : "s"}!`);
    openSubmission(state.currentSubId, false, "preserve");
  });

  $("btn-bulk-move").addEventListener("click", () => {
    const ids = Array.from(state.selectedCardIds);
    if (ids.length) openMoveCardModal(ids);
  });

  $("btn-bulk-delete").addEventListener("click", () => {
    const ids = Array.from(state.selectedCardIds);
    if (!ids.length) return showToast("Select at least one card to delete.");
    const msgEl = $("bulk-delete-warning-text");
    if (msgEl) {
      msgEl.innerHTML = `Caution: If you confirm, <strong>${ids.length} selected card${ids.length === 1 ? "" : "s"}</strong> and any attached scans will be <strong>permanently deleted</strong>. This cannot be undone.`;
    }
    if ($("bulk-delete-warning-modal")) $("bulk-delete-warning-modal").style.display = "flex";
  });

  $("btn-cancel-bulk-delete")?.addEventListener("click", () => {
    if ($("bulk-delete-warning-modal")) $("bulk-delete-warning-modal").style.display = "none";
  });

  $("btn-confirm-bulk-delete")?.addEventListener("click", async () => {
    const ids = Array.from(state.selectedCardIds);
    if ($("bulk-delete-warning-modal")) $("bulk-delete-warning-modal").style.display = "none";
    if (!ids.length) return;
    const res = await apiJson("/api/cards/bulk-delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ card_ids: ids }),
    });
    state.selectedCardIds.clear();
    showToast(`Deleted ${res.deleted_count} card${res.deleted_count === 1 ? "" : "s"}.`);
    openSubmission(state.currentSubId, false, "preserve");
  });

  $("btn-close-move-modal").addEventListener("click", () => ($("move-card-modal").style.display = "none"));
  $("btn-cancel-move-modal").addEventListener("click", () => ($("move-card-modal").style.display = "none"));
  $("btn-confirm-move-modal").addEventListener("click", async () => {
    const targetId = Number($("move-modal-select").value || 0);
    if (!targetId || !state.moveTargetIds.length) return;
    const res = await apiJson("/api/cards/bulk-move", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ card_ids: state.moveTargetIds, target_submission_id: targetId }),
    });
    $("move-card-modal").style.display = "none";
    state.selectedCardIds.clear();
    showToast(`Moved ${res.moved_count} card${res.moved_count === 1 ? "" : "s"} to ${res.target_submission?.title || "new submission"}!`);
    openSubmission(state.currentSubId, false, "preserve");
  });

  $("btn-pull-from-link").addEventListener("click", () => {
    pullAllDataFromLink($("edit-fanatics-url").value);
  });
  $("btn-repull-fanatics-link")?.addEventListener("click", async () => {
    const btn = $("btn-repull-fanatics-link");
    const u = ($("edit-fanatics-url")?.value || "").trim();
    if (!u) {
      showToast("Paste a Fanatics or cert URL first.");
      return;
    }
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Pulling...";
    }
    try {
      await pullAllDataFromLink(u);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "↻ Re-Pull Link";
      }
    }
  });
  $("btn-site-login").addEventListener("click", async () => {
    const targetUrl = $("edit-fanatics-url").value.trim() || "https://www.fanaticscollect.com/";
    try {
      const res = await apiJson("/api/open-browser-session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: targetUrl,
          win_x: Math.round(window.screenX || 0),
          win_y: Math.round(window.screenY || 0),
          win_w: Math.round(window.outerWidth || window.innerWidth || 1200),
          win_h: Math.round(window.outerHeight || window.innerHeight || 800),
        }),
      });
      $("cert-fetch-status").textContent = res.message;
      showToast("Log into Fanatics, then close that browser window.");
    } catch (err) {
      showToast(err.message);
    }
  });
  $("edit-fanatics-url").addEventListener("change", (e) => {
    pullAllDataFromLink(e.target.value);
  });
  $("edit-fanatics-url").addEventListener("paste", () => {
    setTimeout(() => pullAllDataFromLink($("edit-fanatics-url").value), 80);
  });
  $("wiz-fanatics-url").addEventListener("change", (e) => {
    autoExtractFromGradedLink(e.target.value, true);
  });
  $("wiz-fanatics-url").addEventListener("paste", () => {
    setTimeout(() => autoExtractFromGradedLink($("wiz-fanatics-url").value, true), 60);
  });

  $("edit-cert-number").addEventListener("input", autoPromoteStatusIfGraded);
  $("edit-actual-grade").addEventListener("input", autoPromoteStatusIfGraded);

  $("btn-pull-cert").addEventListener("click", () => {
    const certNum = $("edit-cert-number").value.trim();
    if (!certNum) {
      showToast("Enter a cert number first.");
      return;
    }
    pullCertScansForCurrentCard(certNum, false);
  });

  $("btn-pull-value").addEventListener("click", async () => {
    const mktStatus = $("market-fetch-status") || $("cert-fetch-status");
    const cName = ($("edit-card-name")?.value || state.currentCardData?.card_name || "").trim();
    const cNum = ($("edit-card-number")?.value || state.currentCardData?.card_number || "").trim();
    if (mktStatus) mktStatus.textContent = "Searching TCGplayer / eBay Sold pricing for verification...";
    const modalCtrl = openVerifyValueModal(null, { loading: true, cardName: cName, cardNumber: cNum });
    try {
      const res = await apiJson(`/api/cards/${state.currentCardId}/fetch-value?preview=true`, { method: "POST" });
      if (modalCtrl?.setResult) modalCtrl.setResult(res);
      else openVerifyValueModal(res);
      if (mktStatus) mktStatus.textContent = "";
    } catch (err) {
      if (modalCtrl?.setError) modalCtrl.setError(err.message || "Search failed.");
      if (mktStatus) mktStatus.textContent = err.message;
    }
  });

  $("btn-move-card").addEventListener("click", async () => {
    const targetId = Number($("move-card-sub-select").value || 0);
    if (!targetId || !state.currentCardId) {
      showToast("Choose a destination submission first.");
      return;
    }
    const res = await apiJson(`/api/cards/${state.currentCardId}/move`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_submission_id: targetId }),
    });
    if (res.card) {
      state.currentSubId = res.card.submission_id;
      $("card-detail-heading").textContent = `${res.card.card_name} (${res.card.submission_company} • ${res.card.submission_title})`;
      populateMoveSubmissionDropdown(res.card.submission_id);
      showToast(`Moved card to ${res.target_submission?.title || "new submission"}!`);
    }
  });

  $("btn-pull-pc-url").addEventListener("click", async () => {
    const pcUrl = $("edit-pc-url").value.trim();
    if (!pcUrl || !state.currentCardId) {
      showToast("Paste a PriceCharting URL first.");
      return;
    }
    const mktStatus = $("market-fetch-status") || $("cert-fetch-status");
    mktStatus.textContent = "Pulling card details & price from PriceCharting link...";
    try {
      captureCardFormSnapshot();
      $("btn-undo-autofill").style.display = "inline-flex";
      const res = await apiJson(`/api/cards/${state.currentCardId}/fetch-value-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: pcUrl }),
      });
      mktStatus.innerHTML = res.source_url
        ? `${escapeHtml(res.message)} <a href="${escapeHtml(res.source_url)}" target="_blank" rel="noopener noreferrer" style="color:var(--primary)">View on PriceCharting ↗</a>`
        : escapeHtml(res.message);
      if (res.card) {
        state.currentCardData = res.card;
        if (res.card.actual_subgrades) setActualSubgradesUI(res.card.actual_subgrades);
        if (res.card.card_name) {
          $("edit-card-name").value = res.card.card_name;
          if ($("card-detail-heading")) $("card-detail-heading").textContent = `${res.card.card_name} (${res.card.submission_company} • ${res.card.submission_title})`;
        }
        if (res.card.card_number) $("edit-card-number").value = res.card.card_number;
        if (res.card.set_name) $("edit-set-name").value = res.card.set_name;
        if (res.card.market_value != null) setCostInputValue($("edit-market-value"), res.card.market_value);
        if (res.card.raw_market_value != null && $("edit-raw-market-value")) setCostInputValue($("edit-raw-market-value"), res.card.raw_market_value);
        if (res.card.pricecharting_url && $("edit-pc-url")) $("edit-pc-url").value = res.card.pricecharting_url;
        if ($("link-pc-url") && res.source_url) {
          $("link-pc-url").href = res.source_url;
          $("link-pc-url").textContent = res.source_url.toLowerCase().includes("tcgplayer") ? "TCGplayer ↗" : "PriceCharting ↗";
          $("link-pc-url").style.display = "inline-flex";
        }
        updateComputedCardMetrics();
      }
      showToast(res.message || "Updated card details from pricing link!");
    } catch (err) {
      mktStatus.textContent = err.message;
      showToast(err.message);
    }
  });

  $("btn-undo-autofill").addEventListener("click", async () => {
    const snap = state.lastCardSnapshot;
    if (!snap) return;
    $("edit-card-name").value = snap.card_name;
    $("edit-card-year").value = snap.card_year;
    if ($("edit-card-language")) $("edit-card-language").value = snap.language || "";
    $("edit-set-name").value = snap.set_name;
    $("edit-card-number").value = snap.card_number;
    $("edit-actual-grade").value = snap.actual_grade;
    $("edit-market-value").value = snap.market_value;
    setCardStatusValue(snap.status);
    updateComputedCardMetrics();
    await saveCurrentCardChanges(true);
    state.lastCardSnapshot = null;
    $("btn-undo-autofill").style.display = "none";
    $("cert-fetch-status").textContent = "Reverted last auto-filled changes.";
    showToast("Reverted auto-filled changes!");
  });

  // Ctrl+V Paste image directly onto Cert Front / Cert Back slots
  document.querySelectorAll(".paste-target").forEach((slot) => {
    slot.addEventListener("focus", () => (state.activePasteSide = slot.dataset.side));
    slot.addEventListener("click", () => (state.activePasteSide = slot.dataset.side));
  });

  document.addEventListener("paste", async (e) => {
    if (!$("view-card").classList.contains("active") || !state.activePasteSide || !state.currentCardId) return;
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const blob = item.getAsFile();
        if (!blob) continue;
        await uploadDroppedCardScan(state.activePasteSide, blob);
        break;
      }
    }
  });

  $("card-edit-form")?.addEventListener("input", () => { state.cardFormDirty = true; });
  $("card-edit-form")?.addEventListener("change", () => { state.cardFormDirty = true; });

  async function saveCurrentCardChanges(silent = false) {
    if (!state.currentCardId || state.currentView !== "view-card") return false;
    if (silent && !state.cardFormDirty) return false;
    const cardName = $("edit-card-name").value.trim();
    if (!cardName) return;
    const fd = new FormData();
    fd.append("card_name", cardName);
    fd.append("card_year", $("edit-card-year").value.trim());
    fd.append("language", ($("edit-card-language")?.value || "").trim());
    fd.append("set_name", $("edit-set-name").value.trim());
    fd.append("card_number", sanitizeCardNumberInput($("edit-card-number").value));
    fd.append("status", $("edit-status").value);
    fd.append("acquisition_cost", $("edit-acq-cost").value || "0");
    fd.append("grading_cost", $("edit-grade-cost").value || "0");
    fd.append("shipping_cost", $("edit-ship-cost").value || "0");
    if ($("edit-pred-overall")) fd.append("pred_overall", $("edit-pred-overall").value.trim());
    fd.append("pred_corners", $("edit-pred-corners").value);
    fd.append("pred_edges", $("edit-pred-edges").value);
    fd.append("pred_centering", $("edit-pred-centering").value);
    fd.append("pred_surface", $("edit-pred-surface").value);
    fd.append("cert_number", $("edit-cert-number").value.trim());
    if ($("edit-pop-report")) fd.append("pop_report", $("edit-pop-report").value.trim());
    fd.append("actual_grade", $("edit-actual-grade").value.trim());
    syncActualSubgradesHidden();
    fd.append("actual_subgrades", $("edit-actual-subgrades").value.trim());
    fd.append("initial_graded_value", $("edit-initial-graded-value").value);
    fd.append("market_value", $("edit-market-value").value);
    if ($("edit-raw-market-value")) fd.append("raw_market_value", $("edit-raw-market-value").value);
    fd.append("fanatics_url", $("edit-fanatics-url").value.trim());
    if ($("edit-pc-url")) fd.append("pricecharting_url", $("edit-pc-url").value.trim());
    fd.append("sold_price", $("edit-sold-price").value);
    fd.append("selling_fees", $("edit-selling-fees").value || "0");
    fd.append("sold_date", $("edit-sold-date").value);
    if ($("edit-sale-source")) fd.append("sale_source", $("edit-sale-source").value.trim());
    if ($("edit-curated-date")) fd.append("curated_date", $("edit-curated-date").value.trim());
    fd.append("notes", $("edit-notes").value.trim());



    await apiJson(`/api/cards/${state.currentCardId}`, {
      method: "PUT",
      body: fd,
    });
    if (!silent) showToast("Card updated!");
  }

  $("edit-card-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await saveCurrentCardChanges(false);
    openCardDetail(state.currentCardId, false);
  });

  $("edit-card-form").querySelectorAll("input:not([type=file]):not([type=checkbox]):not([type=radio])").forEach((inp) => {
    inp.addEventListener("keydown", async (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        inp.blur();
        await saveCurrentCardChanges(false);
        openCardDetail(state.currentCardId, false);
      }
    });
  });

  document.querySelectorAll(".card-thumb-strip .photo-slot").forEach((slot) => {
    slot.addEventListener("click", () => {
      selectMainCardPhoto(slot.dataset.side);
    });
    slot.addEventListener("dblclick", () => {
      const s = slot.dataset.side || "cert_front";
      const [grp, sd] = s.split("_");
      openCardSpinLightbox(grp, sd);
    });
  });
  const openSelectedLightbox = () => {
    const s = state.selectedCardPhotoSide || "cert_front";
    const [grp, sd] = s.split("_");
    openCardSpinLightbox(grp, sd);
  };
  $("card-main-stage-img")?.addEventListener("click", openSelectedLightbox);
  $("btn-main-lightbox")?.addEventListener("click", (e) => {
    e.stopPropagation();
    openSelectedLightbox();
  });
  $("btn-main-open-file")?.addEventListener("click", (e) => {
    e.stopPropagation();
    const relPath = getCardImageBySide(state.currentCardData, state.selectedCardPhotoSide || "cert_front");
    openLocalPath(relPath, "file");
  });
  $("btn-main-open-folder")?.addEventListener("click", (e) => {
    e.stopPropagation();
    const relPath = getCardImageBySide(state.currentCardData, state.selectedCardPhotoSide || "cert_front");
    openLocalPath(relPath, "folder");
  });
  $("btn-copy-card-name")?.addEventListener("click", async () => {
    const val = ($("edit-card-name")?.value || "").trim();
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
    } catch (_) {
      const tmp = document.createElement("textarea");
      tmp.value = val;
      document.body.appendChild(tmp);
      tmp.select();
      document.execCommand("copy");
      tmp.remove();
    }
    const btn = $("btn-copy-card-name");
    if (btn) {
      const prev = btn.textContent;
      btn.textContent = "✅ Copied";
      setTimeout(() => { btn.textContent = prev; }, 1400);
    }
    showToast(`Copied "${val}"`);
  });
  $("edit-actual-grade")?.addEventListener("input", updateComputedCardMetrics);
  ["edit-actual-corners", "edit-actual-edges", "edit-actual-centering", "edit-actual-surface"].forEach((id) => {
    $(id)?.addEventListener("input", syncActualSubgradesHidden);
  });
  $("edit-raw-market-value")?.addEventListener("input", updateComputedCardMetrics);
  document.querySelectorAll("#card-status-pills .status-pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      setCardStatusValue(btn.dataset.status);
    });
  });
  const curDateEl = $("edit-curated-date");
  const curPickerEl = $("edit-curated-date-picker");
  if (curDateEl) {
    curDateEl.addEventListener("blur", () => {
      const norm = normalizeCuratedDateStr(curDateEl.value);
      if (norm !== curDateEl.value) curDateEl.value = norm;
    });
  }
  if ($("btn-curated-date-cal") && curPickerEl && curDateEl) {
    $("btn-curated-date-cal").addEventListener("click", () => {
      const norm = normalizeCuratedDateStr(curDateEl.value);
      if (/^\d{4}-\d{2}-\d{2}$/.test(norm)) curPickerEl.value = norm;
      if (typeof curPickerEl.showPicker === "function") curPickerEl.showPicker();
      else curPickerEl.click();
    });
    curPickerEl.addEventListener("change", () => {
      if (curPickerEl.value) curDateEl.value = curPickerEl.value;
    });
  }

  ["wiz-raw-front", "wiz-raw-back"].forEach((id) => {
    $(id).addEventListener("change", (e) => {
      if (e.target.files && e.target.files.length >= 2) {
        classifyAndAssignWizardRawPair(e.target.files[0], e.target.files[1]);
      }
    });
  });

  $("btn-swap-raw").addEventListener("click", async () => {
    if (!state.currentCardId) return;
    const res = await apiJson(`/api/cards/${state.currentCardId}/swap-raw`, { method: "POST" });
    if (res.card) {
      state.currentCardData = res.card;
      renderAllCardPhotos(res.card);
      showToast("Swapped Raw Front & Back!");
    }
  });

  document.querySelectorAll(".btn-slot-link").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const act = btn.dataset.action;
      const side = btn.dataset.side;
      if (!act || !side) return;
      if (act === "remove-image") {
        if (!state.currentCardId) return;
        try {
          const res = await apiJson(`/api/cards/${state.currentCardId}/image/${encodeURIComponent(side)}`, { method: "DELETE" });
          if (res.card) {
            state.currentCardData = res.card;
            renderAllCardPhotos(res.card);
            showToast("Image removed from slot.");
          }
        } catch (err) {
          showToast(`Failed to remove image: ${err.message}`);
        }
        return;
      }
      const relPath = getCardImageBySide(state.currentCardData, side);
      const mode = act === "open-file" ? "file" : "folder";
      openLocalPath(relPath, mode);
    });
  });

  $("btn-spin-card").addEventListener("click", toggleLightboxSpin);
  $("btn-zoom-in").addEventListener("click", () => setLightboxZoom(state.lightboxZoom + 0.5));
  $("btn-zoom-out").addEventListener("click", () => setLightboxZoom(state.lightboxZoom - 0.5));
  $("btn-zoom-reset").addEventListener("click", resetLightboxZoom);
  $("btn-lightbox-open-file").addEventListener("click", () => openLocalPath(getCurrentLightboxPath(), "file"));
  $("btn-lightbox-open-folder").addEventListener("click", () => openLocalPath(getCurrentLightboxPath(), "folder"));

  const scene = $("card-3d-scene");
  scene.addEventListener("wheel", (e) => {
    if ($("lightbox").style.display !== "flex") return;
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.25 : -0.25;
    setLightboxZoom(state.lightboxZoom + delta);
  }, { passive: false });

  let _lbDownOnBackdrop = false;
  let _lbJustDragged = false;

  scene.addEventListener("mousedown", (e) => {
    _lbDownOnBackdrop = false;
    if (state.lightboxZoom <= 1) return;
    state.isPanning = true;
    state.panMoved = false;
    state.panStartX = e.clientX - state.lightboxPanX;
    state.panStartY = e.clientY - state.lightboxPanY;
    applyLightboxZoomTransform();
  });

  $("lightbox").addEventListener("mousedown", (e) => {
    _lbDownOnBackdrop = (e.target.id === "lightbox");
  });

  window.addEventListener("mousemove", (e) => {
    if (!state.isPanning) return;
    state.panMoved = true;
    _lbJustDragged = true;
    state.lightboxPanX = e.clientX - state.panStartX;
    state.lightboxPanY = e.clientY - state.panStartY;
    applyLightboxZoomTransform();
  });

  window.addEventListener("mouseup", () => {
    if (state.isPanning) {
      state.isPanning = false;
      applyLightboxZoomTransform();
      setTimeout(() => { _lbJustDragged = false; }, 60);
    }
  });

  scene.addEventListener("click", () => {
    if (state.panMoved) {
      state.panMoved = false;
      return;
    }
    if (state.lightboxZoom > 1) {
      resetLightboxZoom();
      return;
    }
    toggleLightboxSpin();
  });
  $("lightbox-close").addEventListener("click", () => ($("lightbox").style.display = "none"));
  $("lightbox").addEventListener("click", (e) => {
    if (_lbJustDragged || !_lbDownOnBackdrop) return;
    if (e.target.id === "lightbox") $("lightbox").style.display = "none";
  });
  document.addEventListener("keydown", (e) => {
    if ($("lightbox").style.display === "flex") {
      if (e.code === "Space" || e.code === "ArrowLeft" || e.code === "ArrowRight") {
        e.preventDefault();
        toggleLightboxSpin();
      } else if (e.code === "Escape") {
        $("lightbox").style.display = "none";
      }
    }
  });

  const navigateFromStateOrHash = (st) => {
    let target = st;
    if (!target || !target.view) {
      const h = (window.location.hash || "").toLowerCase();
      const mSub = h.match(/^#submission\/(\d+)/);
      const mCard = h.match(/^#card\/(\d+)/);
      if (mSub) target = { view: "submission", subId: Number(mSub[1]) };
      else if (mCard) target = { view: "card", cardId: Number(mCard[1]) };
      else if (h === "#all-cards") target = { view: "all-cards" };
      else if (h === "#wizard") target = { view: "wizard" };
      else target = { view: "home" };
    }
    if (target.view === "submission" && target.subId) {
      openSubmission(target.subId, false, "restore");
    } else if (target.view === "card" && target.cardId) {
      openCardDetail(target.cardId, false);
    } else if (target.view === "all-cards") {
      openAllCardsView(false, "restore");
    } else if (target.view === "wizard") {
      startNewSubmissionWizard(false);
    } else {
      loadHome(false, "restore");
    }
  };

  window.addEventListener("popstate", async (e) => {
    if (state.currentView === "view-card") {
      await saveCurrentCardChanges(true);
      showToast("Card saved.");
    }
    navigateFromStateOrHash(e.state);
  });

  if (!history.state) {
    const h = (window.location.hash || "").toLowerCase();
    if (!h || h === "#home") {
      history.replaceState({ view: "home", hash: "#home" }, "", "#home");
    }
  }
  applyViewPrefs();
  const toggleGlobalView = () => {
    const cur = localStorage.getItem("tcg_view_mode") || "cards";
    localStorage.setItem("tcg_view_mode", cur === "list" ? "cards" : "list");
    applyViewPrefs();
    if (state.currentView === "view-home") loadHome(false, "preserve");
  };
  if ($("btn-refresh-stats")) {
  

  // Global viewport-aware .info-tip handler (never clipped by cards or window edges)
  const _gTip = $("global-info-tip");
  if (_gTip) {
    const showGlobalTip = (el) => {
      const txt = el.getAttribute("data-tip") || "";
      if (!txt) return;
      _gTip.textContent = txt;
      _gTip.style.display = "block";
      const r = el.getBoundingClientRect();
      const tw = _gTip.offsetWidth || 260;
      const th = _gTip.offsetHeight || 60;
      let left = r.left + r.width / 2 - tw / 2;
      left = Math.max(12, Math.min(window.innerWidth - tw - 12, left));
      let top = r.top - th - 10;
      if (top < 10) top = Math.min(window.innerHeight - th - 10, r.bottom + 10);
      _gTip.style.left = `${left}px`;
      _gTip.style.top = `${top}px`;
    };
    document.addEventListener("mouseover", (e) => {
      const tip = e.target.closest?.(".info-tip");
      if (tip) showGlobalTip(tip);
    });
    document.addEventListener("mouseout", (e) => {
      const tip = e.target.closest?.(".info-tip");
      if (tip) _gTip.style.display = "none";
    });
  }

  // Tester Feedback & Pin Dropper
  let _feedbackPin = null;
  function getFeedbackPageContext() {
    const view = state.currentView || "view-home";
    let title = "Home";
    if (view === "view-submission") {
      title = $("sub-title-heading")?.textContent?.trim() || `Submission #${state.currentSubId || ""}`;
    } else if (view === "view-card") {
      title = $("card-detail-title")?.textContent?.trim() || `Card #${state.currentCardId || ""}`;
    } else if (view === "view-all-cards") {
      title = "All Tracked Cards";
    } else if (view === "view-wizard") {
      title = "New Submission";
    }
    return { view, title, hash: window.location.hash || "#home" };
  }

  async function loadFeedbackLog() {
    try {
      const res = await apiJson("/api/feedback");
      const entries = res.entries || [];
      if ($("feedback-log-count")) $("feedback-log-count").textContent = String(entries.length);
      const list = $("feedback-log-list");
      if (list) {
        list.innerHTML = entries.length
          ? entries.slice().reverse().map((e) => `
              <div class="feedback-log-item">
                <div style="display:flex;justify-content:space-between;gap:8px;">
                  <strong>#${e.id} [${escapeHtml(e.category || "Issue")}]</strong>
                  <span class="muted">${escapeHtml((e.timestamp || "").replace("T", " ").slice(0, 19))}</span>
                </div>
                <div class="muted" style="margin:2px 0;">Page: ${escapeHtml(e.page_title || e.page_view || "Unknown")}${e.pin_target ? ` • 📍 ${escapeHtml(e.pin_target)} (${e.pin_x_pct}%, ${e.pin_y_pct}%)` : ""}</div>
                <div>${escapeHtml(e.message || "")}</div>
              </div>
            `).join("")
          : `<div class="muted" style="font-size:12px;">No feedback logged yet.</div>`;
      }
    } catch (_) {}
  }

  function openFeedbackModal() {
    const ctx = getFeedbackPageContext();
    if ($("feedback-page-label")) $("feedback-page-label").textContent = `${ctx.title} (${ctx.view})`;
    const savedName = localStorage.getItem("tcg_tester_name") || "";
    if ($("feedback-tester-name") && !($("feedback-tester-name").value || "").trim()) {
      $("feedback-tester-name").value = savedName;
    }
    $("feedback-modal").style.display = "flex";
    loadFeedbackLog();
  }

  $("btn-floating-feedback")?.addEventListener("click", openFeedbackModal);
  $("btn-close-feedback")?.addEventListener("click", () => { $("feedback-modal").style.display = "none"; });

  $("btn-feedback-drop-pin")?.addEventListener("click", () => {
    $("feedback-modal").style.display = "none";
    const overlay = $("feedback-pin-overlay");
    if (!overlay) return;
    overlay.style.display = "block";
    const onEsc = (ev) => {
      if (ev.key === "Escape") {
        overlay.style.display = "none";
        document.removeEventListener("keydown", onEsc);
        $("feedback-modal").style.display = "flex";
      }
    };
    document.addEventListener("keydown", onEsc);
    overlay.onclick = (ev) => {
      overlay.style.display = "none";
      document.removeEventListener("keydown", onEsc);
      const under = document.elementFromPoint(ev.clientX, ev.clientY);
      const xPct = Number(((ev.clientX / Math.max(1, window.innerWidth)) * 100).toFixed(1));
      const yPct = Number(((ev.clientY / Math.max(1, window.innerHeight)) * 100).toFixed(1));
      let targetDesc = under ? under.tagName.toLowerCase() : "unknown";
      if (under?.id) targetDesc += `#${under.id}`;
      else if (under?.className && typeof under.className === "string") {
        const cls = under.className.trim().split(/\s+/)[0];
        if (cls) targetDesc += `.${cls}`;
      }
      const sec = under?.closest?.("[id]")?.id || "";
      _feedbackPin = { x_pct: xPct, y_pct: yPct, target: targetDesc, section: sec ? `#${sec}` : "" };
      const marker = $("feedback-pin-marker");
      if (marker) {
        marker.style.left = `${ev.clientX}px`;
        marker.style.top = `${ev.clientY}px`;
        marker.style.display = "block";
        setTimeout(() => { marker.style.display = "none"; }, 1800);
      }
      if ($("feedback-pin-status")) {
        $("feedback-pin-status").style.display = "block";
        $("feedback-pin-status").textContent = `📍 Pinned: ${targetDesc} at (${xPct}%, ${yPct}%)${sec ? ` inside #${sec}` : ""}`;
      }
      $("feedback-modal").style.display = "flex";
    };
  });

  $("feedback-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = ($("feedback-message")?.value || "").trim();
    if (!msg) return;
    const testerName = ($("feedback-tester-name")?.value || "").trim();
    if (testerName) localStorage.setItem("tcg_tester_name", testerName);
    const ctx = getFeedbackPageContext();
    const btn = $("btn-submit-feedback");
    if (btn) btn.disabled = true;
    try {
      const res = await apiJson("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          category: $("feedback-category")?.value || "Bug / Issue",
          message: msg,
          tester_name: testerName,
          page_view: ctx.view,
          page_title: ctx.title,
          url_hash: ctx.hash,
          theme: getTheme(),
          screen_size: `${window.innerWidth}x${window.innerHeight}`,
          app_version: CURRENT_APP_VERSION,
          pin_x_pct: _feedbackPin ? _feedbackPin.x_pct : null,
          pin_y_pct: _feedbackPin ? _feedbackPin.y_pct : null,
          pin_target: _feedbackPin ? _feedbackPin.target : "",
          pin_section: _feedbackPin ? _feedbackPin.section : "",
        }),
      });
      $("feedback-message").value = "";
      _feedbackPin = null;
      if ($("feedback-pin-status")) $("feedback-pin-status").style.display = "none";
      await loadFeedbackLog();
      if ($("feedback-modal")) $("feedback-modal").style.display = "none";
      showToast(res.google_form_sent ? "Feedback sent to Google Form & saved to log!" : "Feedback added to living log!");
    } catch (err) {
      showToast(`Feedback error: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  $("feedback-consolidate-files")?.addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    try {
      const res = await apiJson("/api/feedback/consolidate", { method: "POST", body: fd });
      await loadFeedbackLog();
      showToast(`Consolidated ${res.added} new entries (${res.total} total)!`);
    } catch (err) {
      showToast(`Consolidation failed: ${err.message}`);
    } finally {
      e.target.value = "";
    }
  });

  $("btn-refresh-stats").addEventListener("click", async () => {
      await loadHome(false, "preserve");
      showToast("Home stats recalculated!");
    });
  }
  if ($("btn-home-view-mode")) $("btn-home-view-mode").addEventListener("click", toggleGlobalView);
  if ($("btn-sub-view-mode")) $("btn-sub-view-mode").addEventListener("click", toggleGlobalView);
  document.querySelectorAll(".size-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const key = b.dataset.scope === "home" ? "tcg_home_card_size" : "tcg_sub_card_size";
      localStorage.setItem(key, b.dataset.size);
      applyViewPrefs();
    });
  });
  const initHash = (window.location.hash || "").toLowerCase();
  if (initHash && initHash !== "#home") {
    navigateFromStateOrHash(null);
  } else {
    loadHome(false);
  }
});



const CARD_LANGUAGE_OPTIONS = [
  "English",
  "Japanese",
  "Chinese (Traditional)",
  "Chinese (Simplified)",
  "Korean",
  "Indonesian",
  "Thai",
  "Spanish",
  "French",
  "German",
  "Italian",
  "Portuguese",
];

function syncMultiLangDropdownUI(btnId, menuId, selectedSet) {
  const btn = $(btnId);
  const menu = $(menuId);
  if (btn) {
    if (!selectedSet || selectedSet.size === 0) {
      btn.textContent = "🌐 All Languages ▾";
    } else if (selectedSet.size === 1) {
      btn.textContent = `🌐 ${Array.from(selectedSet)[0]} ▾`;
    } else {
      btn.textContent = `🌐 ${selectedSet.size} Languages ▾`;
    }
  }
  if (menu) {
    menu.querySelectorAll("input[type='checkbox'][data-lang]").forEach((cb) => {
      cb.checked = selectedSet.has(cb.dataset.lang);
    });
  }
}

function initMultiLangFilter(dropdownId, btnId, menuId, selectedSet, onChange) {
  const dropdown = $(dropdownId);
  const btn = $(btnId);
  const menu = $(menuId);
  if (!dropdown || !btn || !menu) return;

  menu.innerHTML = "";
  const resetRow = document.createElement("div");
  resetRow.className = "multi-lang-item multi-lang-reset";
  resetRow.textContent = "All Languages (Clear)";
  resetRow.addEventListener("click", (e) => {
    e.stopPropagation();
    selectedSet.clear();
    syncMultiLangDropdownUI(btnId, menuId, selectedSet);
    onChange();
  });
  menu.appendChild(resetRow);

  for (const lang of CARD_LANGUAGE_OPTIONS) {
    const label = document.createElement("label");
    label.className = "multi-lang-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.dataset.lang = lang;
    cb.checked = selectedSet.has(lang);
    cb.addEventListener("change", (e) => {
      e.stopPropagation();
      if (cb.checked) selectedSet.add(lang);
      else selectedSet.delete(lang);
      syncMultiLangDropdownUI(btnId, menuId, selectedSet);
      onChange();
    });
    label.appendChild(cb);
    const span = document.createElement("span");
    span.textContent = lang;
    label.appendChild(span);
    label.addEventListener("click", (e) => e.stopPropagation());
    menu.appendChild(label);
  }

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const isOpen = menu.style.display !== "none";
    document.querySelectorAll(".multi-lang-menu").forEach((m) => (m.style.display = "none"));
    menu.style.display = isOpen ? "none" : "flex";
  });

  document.addEventListener("click", (e) => {
    if (!dropdown.contains(e.target)) {
      menu.style.display = "none";
    }
  });

  syncMultiLangDropdownUI(btnId, menuId, selectedSet);
}

const CURRENT_APP_VERSION = "0.94.2.04";
const CURRENT_UPDATE_BULLETS = [
  "Added Sale Source tracking (auto-tagged 'eBay', 'PSA Offer', 'PSA Vault' on CSV imports, plus editable Sale Source field and sold tile badge).",
  "Removed Curated Date from submission card tiles and ensured Pop pills display in its place.",
  "Fixed '##' card numbers across existing cards and blocked '#' & special characters in Card # inputs.",
  "Added a ↻ Re-Pull Link button next to the Fanatics/Cert URL box, prevented duplicate front images in Cert Back, added a Card Notes popout window, and enabled Esc to close popups.",
];

async function openExternalUrl(url) {
  if (!url || !url.startsWith("http")) return;
  try {
    await apiJson("/api/open-external", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
  } catch (_) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}



window.addEventListener("message", (ev) => {
  if (ev?.data?.type === "inapp-nav" && ev.data.url && activeInAppTabIdx >= 0 && inAppTabs[activeInAppTabIdx]) {
    inAppTabs[activeInAppTabIdx].url = ev.data.url;
    const popout = $("inapp-popout-link");
    if (popout) popout.href = ev.data.url;
  }
});

function maybeShowWelcomeUpdateModal() {
  if (localStorage.getItem("tcg_vault_welcome_disabled_ver") === CURRENT_APP_VERSION) return;
  const modal = $("welcome-update-modal");
  const list = $("welcome-update-bullets");
  const cb = $("welcome-disable-cb");
  const badge = $("welcome-version-badge");
  if (!modal || !list) return;
  if (badge) badge.textContent = `v${CURRENT_APP_VERSION}`;
  const latestItems = (PAGE_HELP_CONTENT?.versions?.[0]?.items) || CURRENT_UPDATE_BULLETS;
  list.innerHTML = latestItems.map((b) => `<li>${escapeHtml(b)}</li>`).join("");
  if (cb) cb.checked = false;
  modal.style.display = "flex";
}

function closeWelcomeUpdateModal() {
  const modal = $("welcome-update-modal");
  const cb = $("welcome-disable-cb");
  if (cb && cb.checked) {
    localStorage.setItem("tcg_vault_welcome_disabled_ver", CURRENT_APP_VERSION);
  }
  if (modal) modal.style.display = "none";
}

$("btn-close-welcome-modal")?.addEventListener("click", closeWelcomeUpdateModal);
$("btn-welcome-got-it")?.addEventListener("click", closeWelcomeUpdateModal);
$("btn-welcome-version-history")?.addEventListener("click", () => {
  closeWelcomeUpdateModal();
  if ($("help-modal")) {
    $("help-modal").style.display = "flex";
    renderHelpTab("versions");
  }
});

$("btn-inapp-copy-link")?.addEventListener("click", async () => {
  const cur = inAppTabs[activeInAppTabIdx];
  if (!cur?.url) return showToast("No webpage open.");
  try {
    await navigator.clipboard.writeText(cur.url);
    showToast("Copied link to clipboard!");
  } catch (_) {
    prompt("Copy this URL:", cur.url);
  }
});

$("btn-inapp-assign-pricing")?.addEventListener("click", () => {
  const cur = inAppTabs[activeInAppTabIdx];
  if (!cur?.url) return showToast("No webpage open.");
  const pcInput = $("edit-pc-url");
  if (!pcInput || $("card-detail-modal")?.style.display === "none") {
    return showToast("Open a card's detail popup first to assign its pricing link.");
  }
  pcInput.value = cur.url;
  const pullBtn = $("btn-pull-from-pc-url");
  if (pullBtn) pullBtn.click();
  showToast("Assigned current webpage as pricing link!");
});

setTimeout(maybeShowWelcomeUpdateModal, 450);


document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.bulkSelectMode) {
    const anyModalOpen = [...document.querySelectorAll(".modal-backdrop")].some((m) => m.style.display === "flex");
    if (!anyModalOpen) {
      state.bulkSelectMode = false;
      state.selectedCardIds.clear();
      updateBulkSelectionBar();
      renderCurrentSubCards();
    }
  }
});

document.addEventListener("wheel", (e) => {
  const strip = e.target.closest(".tile-thumbs");
  if (strip && strip.scrollWidth > strip.clientWidth && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
    e.preventDefault();
    strip.scrollLeft += e.deltaY;
  }
}, { passive: false });


function applySingleValueResultToUI(res, appliedCard) {
  const mktStatus = $("market-fetch-status") || $("cert-fetch-status");
  const uLow = (res.source_url || "").toLowerCase();
  const linkLabel = uLow.includes("tcgplayer.com")
    ? "View on TCGplayer ↗"
    : (uLow.includes("ebay.com") ? "View eBay Sold Comps ↗" : "View on PriceCharting ↗");
  if (mktStatus) {
    mktStatus.innerHTML = res.source_url
      ? `${escapeHtml(res.message || "Value updated.")} <a href="${escapeHtml(res.source_url)}" target="_blank" rel="noopener noreferrer" style="color:var(--primary)">${linkLabel}</a>`
      : escapeHtml(res.message || "Value updated.");
  }
  captureCardFormSnapshot();
  if ($("btn-undo-autofill")) $("btn-undo-autofill").style.display = "inline-flex";
  if (appliedCard) {
    state.currentCardData = appliedCard;
    if (appliedCard.card_name) $("edit-card-name").value = appliedCard.card_name;
    if (appliedCard.set_name) $("edit-set-name").value = appliedCard.set_name;
    if (appliedCard.card_number) $("edit-card-number").value = appliedCard.card_number;
    if (appliedCard.card_year) $("edit-card-year").value = appliedCard.card_year;
    if (appliedCard.language && $("edit-card-language")) $("edit-card-language").value = appliedCard.language;
    if (appliedCard.pricecharting_url && $("edit-pc-url")) $("edit-pc-url").value = appliedCard.pricecharting_url;
    if (appliedCard.raw_market_value != null && $("edit-raw-market-value")) {
      setCostInputValue($("edit-raw-market-value"), appliedCard.raw_market_value);
    }
    if (appliedCard.market_value != null && $("edit-market-value")) {
      $("edit-market-value").value = appliedCard.market_value;
    }
  }
  updateComputedCardMetrics();
}

function openVerifyValueModal(initialRes, opts = {}) {
  const modal = $("verify-value-modal");
  if (!modal) return null;
  let current = initialRes || { card_name: opts.cardName || "", card_number: opts.cardNumber || "" };
  const closeModal = () => { modal.style.display = "none"; };
  $("btn-close-verify-value").onclick = closeModal;
  $("btn-cancel-verify-value").onclick = closeModal;

  const showSearchingState = (queryLabel) => {
    $("verify-value-source-label").textContent = "SEARCHING MARKET SOURCES...";
    $("verify-value-matched-name").textContent = queryLabel || current.card_name || "Searching...";
    $("verify-value-matched-meta").textContent = "Querying TCGplayer (English Pokémon Cards) & market comps...";
    if ($("verify-value-img")) $("verify-value-img").style.display = "none";
    if ($("verify-value-prices")) $("verify-value-prices").innerHTML = "";
    if ($("verify-value-hero-price")) $("verify-value-hero-price").style.display = "none";
    if ($("verify-value-direct-link")) $("verify-value-direct-link").style.display = "none";
    if ($("verify-value-candidates")) {
      $("verify-value-candidates").style.display = "none";
      $("verify-value-candidates").innerHTML = "";
    }
    $("verify-value-msg").innerHTML = `<div class="verify-searching-status"><span>⏳</span><span>Searching for "${escapeHtml(queryLabel || "card")}" — fetching card options &amp; prices...</span></div>`;
    $("btn-confirm-verify-value").disabled = true;
  };

  const renderPreview = (r) => {
    current = r || {};
    const imgEl = $("verify-value-img");
    if (imgEl) {
      if (r.matched_image) {
        imgEl.dataset.triedFallback = "";
        imgEl.onerror = () => {
          if (!imgEl.dataset.triedFallback && imgEl.src.includes("_in_400x400.jpg")) {
            imgEl.dataset.triedFallback = "1";
            imgEl.src = imgEl.src.replace("_in_400x400.jpg", "_200w.jpg");
          } else {
            imgEl.style.display = "none";
          }
        };
        imgEl.src = r.matched_image;
        imgEl.style.display = "block";
        attachHoverPreviewToThumb(imgEl);
      } else {
        imgEl.style.display = "none";
      }
    }
    $("verify-value-source-label").textContent = r.source ? `Matched via ${r.source}${r.is_raw_only ? " (Raw / Not Submitted)" : ""}` : "No Automatic Match Found";
    $("verify-value-matched-name").textContent = r.matched_name || r.card_name || "Unknown Card";
    const metaParts = [r.matched_set || r.suggested_set, (r.matched_number || r.suggested_number) ? `#${r.matched_number || r.suggested_number}` : "", r.matched_language].filter(Boolean);
    $("verify-value-matched-meta").textContent = metaParts.join(" • ") || "Check the link below if this is not the exact card.";
    const pricesEl = $("verify-value-prices");
    const pills = [];
    if (r.raw_price != null) pills.push(`<span class="pill" style="border-color:var(--primary);color:var(--primary);font-weight:800;">Raw: ${fmtMoney(r.raw_price)}</span>`);
    if (r.price != null) pills.push(`<span class="pill" style="border-color:var(--green,#10b981);color:var(--green,#10b981);font-weight:800;">Graded: ${fmtMoney(r.price)}</span>`);
    if (!pills.length) pills.push(`<span class="muted">No price found automatically.</span>`);
    pricesEl.innerHTML = pills.join("");

    const heroBox = $("verify-value-hero-price");
    const heroLabel = $("verify-value-hero-price-label");
    const heroVal = $("verify-value-hero-price-val");
    if (heroBox && heroLabel && heroVal) {
      const displayPrice = (r.price != null) ? r.price : r.raw_price;
      if (displayPrice != null) {
        heroLabel.textContent = (r.price != null) ? "GRADED MARKET" : "RAW MARKET";
        heroVal.textContent = fmtMoney(displayPrice);
        heroBox.style.display = "flex";
      } else {
        heroBox.style.display = "none";
      }
    }

    $("verify-value-msg").textContent = r.message || "";
    const directA = $("verify-value-direct-link");
    if (r.source_url) {
      directA.href = r.source_url;
      directA.style.display = "inline-flex";
    } else {
      directA.style.display = "none";
    }
    const candBox = $("verify-value-candidates");
    const cands = Array.isArray(r.candidates) ? r.candidates : [];
    if (candBox) {
      if (cands.length > 1) {
        candBox.style.display = "flex";
        candBox.innerHTML = `<div style="font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;margin-bottom:2px;">Multiple Matches Found (${cands.length}) — Click to Select (Hover Image to Zoom):</div>` + cands.map((c, idx) => {
          const active = c.source_url && c.source_url === r.source_url;
          const meta = [c.set_name, c.number ? `#${c.number}` : ""].filter(Boolean).join(" • ");
          return `
            <button type="button" class="btn ${active ? "btn-primary" : "btn-secondary"} btn-sm verify-cand-item" data-cand-idx="${idx}" style="display:flex;align-items:center;gap:8px;justify-content:space-between;text-align:left;padding:6px 8px;width:100%;">
              <span style="display:flex;align-items:center;gap:8px;min-width:0;flex:1;">
                ${c.image ? `<img src="${escapeHtml(c.image)}" alt="" class="verify-cand-thumb" style="width:28px;height:38px;object-fit:contain;border-radius:4px;flex-shrink:0;cursor:zoom-in;" />` : ""}
                <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
                  <strong>${escapeHtml(c.name || "Card")}</strong>${meta ? ` <span style="opacity:0.8;font-weight:400;">(${escapeHtml(meta)})</span>` : ""}
                </span>
              </span>
              <span style="font-weight:800;flex-shrink:0;">${c.raw_price != null ? fmtMoney(c.raw_price) : "—"}</span>
            </button>`;
        }).join("");
        candBox.querySelectorAll(".verify-cand-thumb").forEach((img) => attachHoverPreviewToThumb(img));
        candBox.querySelectorAll(".verify-cand-item").forEach((btn) => {
          btn.onclick = async () => {
            const chosen = cands[Number(btn.dataset.candIdx)];
            if (!chosen) return;
            if (chosen.raw_price == null && chosen.source_url && state.currentCardId) {
              btn.disabled = true;
              try {
                const fetched = await apiJson(`/api/cards/${state.currentCardId}/fetch-value-url`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ url: chosen.source_url, preview: true }),
                });
                chosen.raw_price = fetched.raw_price;
                chosen.set_name = fetched.matched_set || chosen.set_name;
                chosen.number = fetched.matched_number || chosen.number;
                chosen.image = fetched.matched_image || chosen.image;
              } catch (_) {}
              btn.disabled = false;
            }
            renderPreview({
              ...current,
              raw_price: chosen.raw_price,
              source: chosen.source || current.source,
              source_url: chosen.source_url || current.source_url,
              matched_name: chosen.name || current.matched_name,
              matched_set: chosen.set_name || "",
              matched_number: chosen.number || "",
              matched_language: chosen.language || current.matched_language || "English",
              matched_image: chosen.image || current.matched_image,
              suggested_set: chosen.set_name || current.suggested_set,
              suggested_number: chosen.number || current.suggested_number,
              message: `Selected ${chosen.name}${chosen.set_name ? " (" + chosen.set_name + ")" : ""}: ${chosen.raw_price != null ? fmtMoney(chosen.raw_price) : "No price"}`,
            });
          };
        });
      } else {
        candBox.style.display = "none";
        candBox.innerHTML = "";
      }
    }
    $("verify-value-custom-url").value = "";
    $("btn-confirm-verify-value").disabled = (r.raw_price == null && r.price == null);
  };

  if (opts.loading) {
    const initQ = [opts.cardName || "", opts.cardNumber || ""].filter(Boolean).join(" ");
    if ($("verify-value-requery-input")) $("verify-value-requery-input").value = initQ;
    showSearchingState(initQ);
  } else {
    renderPreview(initialRes);
    if ($("verify-value-requery-input")) {
      $("verify-value-requery-input").value = [initialRes?.card_name || "", initialRes?.card_number || ""].filter(Boolean).join(" ");
    }
  }

  const runRequery = async () => {
    const q = ($("verify-value-requery-input")?.value || "").trim();
    if (!q || !state.currentCardId) return;
    const b = $("btn-verify-value-requery");
    if (b) { b.disabled = true; b.textContent = "Searching..."; }
    showSearchingState(q);
    try {
      const res = await apiJson(`/api/cards/${state.currentCardId}/fetch-value?preview=true&q=${encodeURIComponent(q)}`, { method: "POST" });
      renderPreview(res);
    } catch (err) {
      $("verify-value-msg").textContent = err.message || "Search failed.";
      showToast(err.message || "Search failed.");
    } finally {
      if (b) { b.disabled = false; b.textContent = "🔍 Re-Search"; }
    }
  };
  if ($("btn-verify-value-requery")) {
    $("btn-verify-value-requery").onclick = runRequery;
  }
  if ($("verify-value-requery-input")) {
    $("verify-value-requery-input").onkeydown = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        runRequery();
      }
    };
  }
  if ($("verify-value-custom-url")) {
    $("verify-value-custom-url").onkeydown = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        $("btn-verify-pull-custom")?.click();
      }
    };
  }

  const buildSearchQuery = () => {
    const typed = ($("verify-value-requery-input")?.value || "").trim();
    if (typed) return typed;
    const nm = (current.card_name || $("edit-card-name")?.value || "").trim();
    const num = (current.suggested_number || current.matched_number || $("edit-card-number")?.value || "").trim();
    return [nm, num].filter(Boolean).join(" ");
  };
  $("btn-verify-open-tcg").onclick = () => {
    const q = buildSearchQuery();
    const target = `https://www.tcgplayer.com/search/pokemon/product?Language=English&productLineName=pokemon&q=${encodeURIComponent(q)}&view=grid&ProductTypeName=Cards&page=1`;
    openExternalUrl(target);
    $("verify-value-custom-url").focus();
  };
  $("btn-verify-open-pc").onclick = () => {
    const q = buildSearchQuery();
    const target = `https://www.pricecharting.com/search-products?q=${encodeURIComponent(q)}&type=prices`;
    openExternalUrl(target);
    $("verify-value-custom-url").focus();
  };

  $("btn-verify-pull-custom").onclick = async () => {
    const customUrl = $("verify-value-custom-url").value.trim();
    if (!customUrl) return showToast("Paste a TCGplayer or PriceCharting URL first.");
    const btn = $("btn-verify-pull-custom");
    btn.disabled = true;
    btn.textContent = "Checking...";
    try {
      const res = await apiJson(`/api/cards/${state.currentCardId}/fetch-value-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: customUrl, preview: true }),
      });
      renderPreview({ ...current, ...res, search_url: current.search_url });
    } catch (err) {
      showToast(err.message || "Could not read that URL.");
    } finally {
      btn.disabled = false;
      btn.textContent = "🔗 Check Link";
    }
  };

  $("btn-confirm-verify-value").onclick = async () => {
    const btn = $("btn-confirm-verify-value");
    btn.disabled = true;
    btn.textContent = "Applying...";
    try {
      const applied = await apiJson(`/api/cards/${state.currentCardId}/apply-value`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          price: current.price,
          raw_price: current.raw_price,
          source: current.source || "",
          source_url: current.source_url || "",
          set_name: current.suggested_set || current.matched_set || "",
          card_number: current.suggested_number || current.matched_number || "",
          language: current.matched_language || "",
          matched_image: current.matched_image || "",
        }),
      });
      applySingleValueResultToUI(current, applied.card);
      if (applied.card?.raw_front_image && state.currentCardId) {
        openCardDetail(state.currentCardId, false);
      }
      closeModal();
      showToast("Verified card value applied!");
    } catch (err) {
      showToast(err.message || "Failed to apply value.");
    } finally {
      btn.disabled = false;
      btn.textContent = "✅ Confirm & Apply";
    }
  };

  modal.style.display = "flex";
  return {
    setResult: (res) => {
      renderPreview(res);
      if ($("verify-value-requery-input") && !$("verify-value-requery-input").value.trim()) {
        $("verify-value-requery-input").value = [res?.card_name || "", res?.card_number || ""].filter(Boolean).join(" ");
      }
    },
    setError: (msg) => {
      $("verify-value-source-label").textContent = "Search Error";
      $("verify-value-msg").textContent = msg || "Could not complete search.";
    },
  };
}

function openBulkVerifyValueModal(items) {
  const modal = $("bulk-verify-value-modal");
  const listEl = $("bulk-verify-list");
  if (!modal || !listEl) return;
  const closeModal = () => { modal.style.display = "none"; };
  $("btn-close-bulk-verify").onclick = closeModal;
  $("btn-cancel-bulk-verify").onclick = closeModal;

  const stateRows = items.map((it) => ({ card: it.card, preview: it.preview || {} }));

  const renderRows = () => {
    listEl.innerHTML = stateRows.map((row, idx) => {
      const c = row.card;
      const p = row.preview;
      const hasVal = p.raw_price != null || p.price != null;
      const valText = [
        p.raw_price != null ? `Raw: ${fmtMoney(p.raw_price)}` : null,
        p.price != null ? `Graded: ${fmtMoney(p.price)}` : null,
      ].filter(Boolean).join(" • ") || "No price found";
      const matchMeta = [p.matched_name || "—", p.matched_set || p.suggested_set, (p.matched_number || p.suggested_number) ? `#${p.matched_number || p.suggested_number}` : ""].filter(Boolean).join(" • ");
      return `
        <div class="bulk-verify-row" data-idx="${idx}" style="display:flex;flex-direction:column;gap:6px;background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:10px;">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <input type="checkbox" class="bulk-verify-cb" data-idx="${idx}" ${hasVal ? "checked" : ""} />
            <div style="flex:1;min-width:200px;">
              <div style="font-weight:800;font-size:13px;">${escapeHtml(c.card_name)} ${c.card_number ? `#${escapeHtml(c.card_number)}` : ""} <span class="pill" style="font-size:10px;">${escapeHtml(c.status || "")}</span></div>
              <div class="muted" style="font-size:12px;">Match: <strong>${escapeHtml(matchMeta)}</strong></div>
            </div>
            <div style="font-weight:800;font-size:12.5px;color:${hasVal ? "var(--primary)" : "var(--muted)"};">${escapeHtml(valText)}</div>
            ${p.source_url ? `<a href="${escapeHtml(p.source_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-ghost btn-sm" style="font-size:11px;">View ↗</a>` : ""}
            <button type="button" class="btn btn-secondary btn-sm bulk-pick-tcg-btn" data-idx="${idx}" style="font-size:11px;">TCGplayer ↗</button>
            <button type="button" class="btn btn-secondary btn-sm bulk-pick-pc-btn" data-idx="${idx}" style="font-size:11px;">PriceCharting ↗</button>
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            <input type="url" class="theme-input bulk-custom-url-input" data-idx="${idx}" placeholder="If wrong match, paste exact TCGplayer / PriceCharting URL here..." style="flex:1;font-size:11.5px;padding:5px 8px;" />
            <button type="button" class="btn btn-secondary btn-sm bulk-check-url-btn" data-idx="${idx}" style="font-size:11px;">🔗 Check</button>
          </div>
        </div>
      `;
    }).join("");

    listEl.querySelectorAll(".bulk-pick-tcg-btn").forEach((b) => {
      b.onclick = () => {
        const idx = Number(b.dataset.idx);
        const r = stateRows[idx].preview;
        const c = stateRows[idx].card;
        const q = [c.card_name || "", c.card_number || ""].filter(Boolean).join(" ");
        const target = `https://www.tcgplayer.com/search/pokemon/product?Language=English&productLineName=pokemon&q=${encodeURIComponent(q)}&view=grid&ProductTypeName=Cards&page=1`;
        openExternalUrl(target);
        listEl.querySelector(`.bulk-custom-url-input[data-idx="${idx}"]`)?.focus();
      };
    });
    listEl.querySelectorAll(".bulk-pick-pc-btn").forEach((b) => {
      b.onclick = () => {
        const idx = Number(b.dataset.idx);
        const c = stateRows[idx].card;
        const q = [c.card_name || "", c.card_number || ""].filter(Boolean).join(" ");
        openExternalUrl(`https://www.pricecharting.com/search-products?q=${encodeURIComponent(q)}&type=prices`);
        listEl.querySelector(`.bulk-custom-url-input[data-idx="${idx}"]`)?.focus();
      };
    });

    listEl.querySelectorAll(".bulk-check-url-btn").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        const inp = listEl.querySelector(`.bulk-custom-url-input[data-idx="${idx}"]`);
        const u = inp?.value?.trim();
        if (!u) return showToast("Paste a URL first.");
        b.disabled = true;
        b.textContent = "...";
        try {
          const res = await apiJson(`/api/cards/${stateRows[idx].card.id}/fetch-value-url`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: u, preview: true }),
          });
          stateRows[idx].preview = { ...stateRows[idx].preview, ...res };
          renderRows();
        } catch (err) {
          showToast(err.message || "Could not check URL.");
        } finally {
          b.disabled = false;
          b.textContent = "🔗 Check";
        }
      };
    });
  };

  renderRows();

  $("btn-confirm-bulk-verify").onclick = async () => {
    const cbs = [...listEl.querySelectorAll(".bulk-verify-cb:checked")];
    if (!cbs.length) return showToast("Check at least one card to apply.");
    const btn = $("btn-confirm-bulk-verify");
    btn.disabled = true;
    let appliedCount = 0;
    try {
      for (const cb of cbs) {
        const idx = Number(cb.dataset.idx);
        const row = stateRows[idx];
        const p = row.preview;
        if (p.raw_price == null && p.price == null) continue;
        btn.textContent = `Applying ${appliedCount + 1}/${cbs.length}...`;
        await apiJson(`/api/cards/${row.card.id}/apply-value`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            price: p.price,
            raw_price: p.raw_price,
            source: p.source || "",
            source_url: p.source_url || "",
            set_name: p.suggested_set || p.matched_set || "",
            card_number: p.suggested_number || p.matched_number || "",
            matched_image: p.matched_image || "",
          }),
        });
        appliedCount++;
      }
      closeModal();
      showToast(`Applied verified values to ${appliedCount} card(s)!`);
      openSubmission(state.currentSubId, false, "preserve");
    } catch (err) {
      showToast(err.message || "Error applying bulk values.");
    } finally {
      btn.disabled = false;
      btn.textContent = "✅ Apply Selected Matches";
    }
  };

  modal.style.display = "flex";
}


// Card Image OCR Scanner (Single Card & Bulk)
document.addEventListener("DOMContentLoaded", () => {
  $("btn-scan-card-image")?.addEventListener("click", async () => {
    if (!state.currentCardId) return;
    const btn = $("btn-scan-card-image");
    if (btn) { btn.disabled = true; btn.textContent = "📷 Scanning..."; }
    try {
      const res = await apiJson(`/api/cards/${state.currentCardId}/scan-image`, { method: "POST" });
      if (res.card) {
        state.currentCardData = res.card;
        if (res.card.card_name) $("edit-card-name").value = res.card.card_name;
        if (res.card.card_number) $("edit-card-number").value = res.card.card_number;
      }
      showToast(res.message || "Scan complete.");
    } catch (err) {
      showToast(err.message || "Could not scan card photo.");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "📷 Scan Card Photo"; }
    }
  });

  $("btn-bulk-scan-images")?.addEventListener("click", async () => {
    const ids = [...state.selectedCardIds];
    if (!ids.length) return showToast("Select at least one card first.");
    const btn = $("btn-bulk-scan-images");
    if (btn) btn.disabled = true;
    let ok = 0;
    try {
      for (let i = 0; i < ids.length; i++) {
        if (btn) btn.textContent = `📷 ${i + 1}/${ids.length}...`;
        try {
          const res = await apiJson(`/api/cards/${ids[i]}/scan-image`, { method: "POST" });
          if (res?.success) ok++;
        } catch (_) {}
      }
      showToast(`Scanned ${ok}/${ids.length} card photos for name & number.`);
      openSubmission(state.currentSubId, false, "preserve");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "📷 Scan Photos"; }
    }
  });
});


function sanitizeCardNumberInput(val) {
  return String(val || "").replace(/[^A-Za-z0-9/\-\s]/g, "").replace(/\s+/g, " ").trimStart();
}

["edit-card-number", "wiz-card-number"].forEach((id) => {
  const el = $(id);
  if (!el) return;
  const cleanHandler = () => {
    const cleaned = sanitizeCardNumberInput(el.value);
    if (el.value !== cleaned) el.value = cleaned;
  };
  el.addEventListener("input", cleanHandler);
  el.addEventListener("paste", () => setTimeout(cleanHandler, 0));
});

// Notes Popout Modal
function openNotesPopoutModal() {
  const modal = $("notes-popout-modal");
  const ta = $("notes-popout-textarea");
  const srcTa = $("edit-notes");
  const lbl = $("notes-popout-card-label");
  if (!modal || !ta || !srcTa) return;
  ta.value = srcTa.value || "";
  if (lbl) {
    const cname = ($("edit-card-name")?.value || state.currentCardData?.card_name || "").trim();
    const cnum = ($("edit-card-number")?.value || state.currentCardData?.card_number || "").trim();
    lbl.textContent = cname ? (cnum ? `${cname} #${cnum}` : cname) : "";
  }
  modal.style.display = "flex";
  setTimeout(() => {
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
  }, 30);
}

function closeNotesPopoutModal() {
  const modal = $("notes-popout-modal");
  if (modal) modal.style.display = "none";
}

$("btn-popout-notes")?.addEventListener("click", openNotesPopoutModal);
$("btn-close-notes-popout")?.addEventListener("click", closeNotesPopoutModal);
$("btn-done-notes-popout")?.addEventListener("click", closeNotesPopoutModal);
$("notes-popout-textarea")?.addEventListener("input", () => {
  const srcTa = $("edit-notes");
  if (!srcTa) return;
  srcTa.value = $("notes-popout-textarea").value;
  srcTa.dispatchEvent(new Event("input", { bubbles: true }));
});
$("notes-popout-modal")?.addEventListener("click", (e) => {
  if (e.target === $("notes-popout-modal")) closeNotesPopoutModal();
});

// Global Esc key closes topmost open modal/popup
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const lb = $("lightbox");
  if (lb && getComputedStyle(lb).display !== "none") {
    lb.style.display = "none";
    return;
  }
  const openModals = Array.from(document.querySelectorAll(".modal-backdrop")).filter((m) => {
    const st = getComputedStyle(m);
    return st.display !== "none" && st.visibility !== "hidden";
  });
  if (!openModals.length) return;
  openModals.sort((a, b) => (parseInt(getComputedStyle(a).zIndex || "0", 10) || 0) - (parseInt(getComputedStyle(b).zIndex || "0", 10) || 0));
  const top = openModals[openModals.length - 1];
  if (top.id === "welcome-update-modal" && typeof closeWelcomeUpdateModal === "function") {
    closeWelcomeUpdateModal();
  } else {
    top.style.display = "none";
  }
});
