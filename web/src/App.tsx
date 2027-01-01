import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { BacktestSection } from './components/BacktestSection';
import { ExcelPreview } from './components/ExcelPreview';
import { PeerComparison } from './components/PeerComparison';
import type {
  BacktestLeaderboard,
  EntityId,
  PeersSummary,
  SignificantItemsData,
  VarianceBridges,
  WorkbookPreview,
} from './types';

const ENTITIES: EntityId[] = ['JPM', 'GS', 'MS'];
const RAW_GITHUB_BASE =
  'https://raw.githubusercontent.com/JAMIEL-J/jpmc-pit-fpa-forecast-engine/main/output';

export default function App() {
  const [selectedEntity, setSelectedEntity] = useState<EntityId>('JPM');
  const [peers, setPeers] = useState<PeersSummary | null>(null);
  const [leaderboard, setLeaderboard] = useState<BacktestLeaderboard | null>(
    null
  );
  const [bridges, setBridges] = useState<VarianceBridges | null>(null);
  const [sigItems, setSigItems] = useState<SignificantItemsData | null>(null);

  const [preview, setPreview] = useState<WorkbookPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState<boolean>(true);
  const [previewError, setPreviewError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function loadSummaryData() {
      const [pRes, lRes, bRes, sRes] = await Promise.all([
        fetch('/data/peers_summary.json'),
        fetch('/data/backtest_leaderboard.json'),
        fetch('/data/variance_bridges.json'),
        fetch('/data/significant_items.json'),
      ]);
      if (!active) return;
      if (pRes.ok) setPeers((await pRes.json()) as PeersSummary);
      if (lRes.ok) setLeaderboard((await lRes.json()) as BacktestLeaderboard);
      if (bRes.ok) setBridges((await bRes.json()) as VarianceBridges);
      if (sRes.ok) setSigItems((await sRes.json()) as SignificantItemsData);
    }
    loadSummaryData().catch((err) => {
      console.error('Failed to load dashboard JSON:', err);
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setPreviewLoading(true);
    setPreviewError(null);
    fetch(`/data/preview/${selectedEntity}.json`)
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(
            `Could not load /data/preview/${selectedEntity}.json (${res.status})`
          );
        }
        const json = (await res.json()) as WorkbookPreview;
        if (active) {
          setPreview(json);
          setPreviewLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setPreviewError(err instanceof Error ? err.message : String(err));
          setPreviewLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [selectedEntity]);

  const xlsxUrl = `${RAW_GITHUB_BASE}/${selectedEntity}_FY25_FY26_FPA_Model.xlsx`;
  const generatedAt =
    preview?.generated_at_utc ?? peers?.generated_at_utc ?? '—';

  return (
    <div className="min-h-screen bg-[#0A0A0B] text-[#E5E7EB]">
      {/* Header Bar */}
      <header className="border-b border-[#27272A] bg-[#111114]">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-5 py-3.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-sm font-semibold tracking-tight text-[#E5E7EB] sm:text-base">
                G-SIB Point-in-Time FP&amp;A Preview Engine
              </h1>
              <span className="border border-[#27272A] bg-[#0A0A0B] px-2 py-0.5 font-mono text-[10px] tracking-wider text-[#9CA3AF]">
                US GAAP · CECL (ASC 326)
              </span>
            </div>
            <p className="mt-0.5 font-mono text-[10px] text-[#9CA3AF] tabular-nums">
              generated_at_utc: {generatedAt} · Zero client-side P&amp;L math
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {/* Bank Selector */}
            <div className="flex border border-[#27272A] bg-[#0A0A0B] font-mono text-xs">
              {ENTITIES.map((eid) => (
                <button
                  key={eid}
                  type="button"
                  onClick={() => setSelectedEntity(eid)}
                  className={`border-r border-[#27272A] px-3.5 py-1.5 font-medium last:border-r-0 transition-colors ${
                    selectedEntity === eid
                      ? 'bg-[#38BDF8]/15 text-[#38BDF8]'
                      : 'text-[#9CA3AF] hover:bg-[#16161B] hover:text-[#E5E7EB]'
                  }`}
                >
                  {eid}
                </button>
              ))}
            </div>

            {/* Download .xlsx */}
            <a
              href={xlsxUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 border border-[#27272A] bg-[#16161B] px-3 py-1.5 font-mono text-xs font-medium text-[#E5E7EB] transition-colors hover:border-[#38BDF8] hover:text-[#38BDF8]"
            >
              <Download className="h-3.5 w-3.5" />
              Download .xlsx
            </a>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1440px] space-y-5 px-5 py-5">
        <ExcelPreview
          preview={preview}
          loading={previewLoading}
          error={previewError}
        />

        <PeerComparison
          data={peers}
          selectedEntity={selectedEntity}
          onSelectEntity={setSelectedEntity}
        />

        <BacktestSection
          leaderboard={leaderboard}
          bridges={bridges}
          sigItems={sigItems}
          selectedEntity={selectedEntity}
        />
      </main>

      {/* Governance Footer */}
      <footer className="mt-6 border-t border-[#27272A] bg-[#111114]">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-5 py-4 text-[11px] text-[#9CA3AF]">
          <p>
            <span className="font-mono font-semibold text-[#E5E7EB]">
              SR 26-2 Governance Note:
            </span>{' '}
            Conceptual portfolio case study demonstrating point-in-time EDGAR
            ingestion, LibreOffice-evaluated Excel modeling, and additive
            variance decomposition. Not an institutionally validated model and
            not investment advice.
          </p>
          <span className="font-mono text-[10px] text-[#6B7280]">
            JPM · GS · MS
          </span>
        </div>
      </footer>
    </div>
  );
}
