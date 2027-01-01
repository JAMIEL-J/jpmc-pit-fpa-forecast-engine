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

const ENTITIES: EntityId[] = ['JPM', 'BAC', 'C', 'WFC', 'GS', 'MS'];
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
    <div className="min-h-screen bg-[#F7F6F3] text-[#2F3437]">
      {/* Minimal Editorial Header */}
      <header className="sticky top-0 z-40 border-b border-[#EAEAEA] bg-[#FFFFFF]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-[17px] font-semibold tracking-[-0.02em] text-[#111111]">
                G-SIB Point-in-Time FP&amp;A Preview Engine
              </h1>
              <span className="rounded-full bg-[#F7F6F3] px-2.5 py-0.5 text-[11px] font-medium tracking-[0.03em] text-[#787774] border border-[#EAEAEA]">
                US GAAP · CECL (ASC 326)
              </span>
            </div>
            <p className="mt-0.5 text-[12px] text-[#787774] tabular-nums">
              Generated {generatedAt} · Read-only workbook cache · Zero client-side P&amp;L math
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {/* Bank Selector */}
            <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
              {ENTITIES.map((eid) => (
                <button
                  key={eid}
                  type="button"
                  onClick={() => setSelectedEntity(eid)}
                  className={`rounded-[5px] px-3.5 py-1.5 text-[12px] font-medium transition-colors ${
                    selectedEntity === eid
                      ? 'bg-[#FFFFFF] text-[#111111] border border-[#EAEAEA]'
                      : 'text-[#787774] hover:text-[#111111] border border-transparent'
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
              className="inline-flex items-center gap-2 rounded-md bg-[#111111] px-3.5 py-2 text-[12px] font-medium text-[#FFFFFF] transition-all hover:bg-[#333333] active:scale-[0.98]"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={2} />
              Download .xlsx
            </a>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1360px] space-y-8 px-6 py-8">
        <div className="animate-reveal">
          <ExcelPreview
            preview={preview}
            loading={previewLoading}
            error={previewError}
          />
        </div>

        <div className="animate-reveal" style={{ animationDelay: '60ms' }}>
          <PeerComparison
            data={peers}
            selectedEntity={selectedEntity}
            onSelectEntity={setSelectedEntity}
          />
        </div>

        <div className="animate-reveal" style={{ animationDelay: '120ms' }}>
          <BacktestSection
            leaderboard={leaderboard}
            bridges={bridges}
            sigItems={sigItems}
            selectedEntity={selectedEntity}
          />
        </div>
      </main>

      {/* Minimal Governance Footer */}
      <footer className="mt-10 border-t border-[#EAEAEA] bg-[#FFFFFF]">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-3 px-6 py-6 text-[12px] text-[#787774]">
          <p className="max-w-4xl leading-relaxed">
            <span className="font-semibold text-[#111111]">
              SR 26-2 Governance Note:
            </span>{' '}
            Conceptual portfolio case study demonstrating point-in-time EDGAR
            ingestion, LibreOffice-evaluated Excel modeling, and additive
            variance decomposition. Not an institutionally validated model and
            not investment advice.
          </p>
          <span className="text-[11px] font-medium tracking-[0.06em] text-[#9B9A97]">
            JPM · BAC · C · WFC · GS · MS
          </span>
        </div>
      </footer>
    </div>
  );
}
