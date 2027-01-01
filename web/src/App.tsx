import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download } from 'lucide-react';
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
import { formatPctFromRatio, formatUsdM } from './utils/format';

export type Region = 'US' | 'UK';
type UkEntityId = 'HSBC' | 'STAN';

const US_ENTITIES: EntityId[] = ['JPM', 'BAC', 'C', 'WFC', 'GS', 'MS'];
const UK_ENTITIES: UkEntityId[] = ['HSBC', 'STAN'];
const RAW_REPO_BASE =
  'https://raw.githubusercontent.com/JAMIEL-J/jpmc-pit-fpa-forecast-engine/main';

export default function App() {
  const [region, setRegion] = useState<Region>('US');
  const [selectedEntity, setSelectedEntity] = useState<EntityId>('JPM');
  const [selectedUkEntity, setSelectedUkEntity] = useState<UkEntityId>('HSBC');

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
    if (region !== 'US') return;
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
  }, [selectedEntity, region]);

  const isUk = region === 'UK';
  const downloadUrl = isUk
    ? `${RAW_REPO_BASE}/data/ifrs/${selectedUkEntity.toLowerCase()}_quarterly.csv`
    : `${RAW_REPO_BASE}/output/${selectedEntity}_FY25_FY26_FPA_Model.xlsx`;
  const generatedAt =
    peers?.generated_at_utc ?? preview?.generated_at_utc ?? '—';

  const activeUkPeer = peers?.peers.find(
    (p) => (p.entity_id as string) === selectedUkEntity
  );

  return (
    <div className="min-h-screen bg-[#F7F6F3] text-[#2F3437]">
      {/* Minimal Editorial Header with Top-Level US / UK Slicer */}
      <header className="sticky top-0 z-40 border-b border-[#EAEAEA] bg-[#FFFFFF]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-3 px-6 py-3.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-[17px] font-semibold tracking-[-0.02em] text-[#111111]">
                G-SIB Point-in-Time FP&amp;A Preview Engine
              </h1>
              {isUk ? (
                <span className="rounded-full border border-[#1F6C9F]/20 bg-[#E1F3FE] px-2.5 py-0.5 text-[11px] font-medium tracking-[0.02em] text-[#1F6C9F]">
                  IFRS 9 · IR Data Packs
                </span>
              ) : (
                <span className="rounded-full border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-0.5 text-[11px] font-medium tracking-[0.02em] text-[#787774]">
                  US GAAP · CECL (ASC 326)
                </span>
              )}
            </div>
            <p className="mt-0.5 text-[12px] text-[#787774] tabular-nums">
              Generated {generatedAt} · Zero client-side P&amp;L math
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* Global US / UK Region Slicer */}
            <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
              <button
                type="button"
                onClick={() => setRegion('US')}
                className={`rounded-[5px] px-3 py-1.5 text-[12px] font-medium transition-colors whitespace-nowrap ${
                  region === 'US'
                    ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                    : 'border border-transparent text-[#787774] hover:text-[#111111]'
                }`}
              >
                US Banks
              </button>
              <button
                type="button"
                onClick={() => setRegion('UK')}
                className={`rounded-[5px] px-3 py-1.5 text-[12px] font-medium transition-colors whitespace-nowrap ${
                  region === 'UK'
                    ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                    : 'border border-transparent text-[#787774] hover:text-[#111111]'
                }`}
              >
                UK Banks
              </button>
            </div>

            {/* Region-Scoped Bank Selector */}
            {isUk ? (
              <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                {UK_ENTITIES.map((eid) => (
                  <button
                    key={eid}
                    type="button"
                    onClick={() => setSelectedUkEntity(eid)}
                    className={`rounded-[5px] px-3 py-1.5 text-[12px] font-medium transition-colors ${
                      selectedUkEntity === eid
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    {eid}
                  </button>
                ))}
              </div>
            ) : (
              <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                {US_ENTITIES.map((eid) => (
                  <button
                    key={eid}
                    type="button"
                    onClick={() => setSelectedEntity(eid)}
                    className={`rounded-[5px] px-3 py-1.5 text-[12px] font-medium transition-colors ${
                      selectedEntity === eid
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    {eid}
                  </button>
                ))}
              </div>
            )}

            {/* Download */}
            <a
              href={downloadUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 rounded-md bg-[#111111] px-3.5 py-2 text-[12px] font-medium text-[#FFFFFF] transition-all hover:bg-[#333333] active:scale-[0.98]"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={2} />
              {isUk ? 'Download CSV' : 'Download .xlsx'}
            </a>
          </div>
        </div>
      </header>

      {/* Main Content — Fully Scoped to Selected Region */}
      <main className="mx-auto max-w-[1360px] space-y-6 px-6 py-8">
        {isUk ? (
          <>
            {/* Selected UK Bank IFRS 9 Snapshot Card */}
            <section className="overflow-hidden rounded-xl border border-[#EAEAEA] bg-[#FFFFFF]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAEAEA] px-6 py-4">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-[#111111]">
                    {selectedUkEntity === 'HSBC'
                      ? 'HSBC Holdings plc'
                      : 'Standard Chartered PLC'}{' '}
                    ({selectedUkEntity})
                  </h2>
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#EDF3EC] px-2.5 py-0.5 text-[10px] font-semibold text-[#346538]">
                    <CheckCircle2 className="h-3 w-3" strokeWidth={2} />
                    19 qtrs · $0.00M bridged ties
                  </span>
                </div>
                <span className="text-[11px] text-[#787774]">
                  Official IR Data Packs (2022–Q3&apos;26)
                </span>
              </div>

              {activeUkPeer && (
                <div className="grid grid-cols-2 divide-y divide-[#EAEAEA] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
                  <div className="px-6 py-5">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                      FY25 Net Rev
                    </p>
                    <p className="mt-1 text-[20px] font-semibold text-[#111111] tabular-nums">
                      {formatUsdM(activeUkPeer.fy25_net_rev_m)}
                    </p>
                  </div>
                  <div className="px-6 py-5">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                      Efficiency Ratio
                    </p>
                    <p className="mt-1 text-[20px] font-semibold text-[#111111] tabular-nums">
                      {formatPctFromRatio(activeUkPeer.efficiency_ratio)}
                    </p>
                  </div>
                  <div className="px-6 py-5">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                      ECL / Net Rev
                    </p>
                    <p className="mt-1 text-[20px] font-semibold text-[#111111] tabular-nums">
                      {formatPctFromRatio(activeUkPeer.credit_cost_ratio)}
                    </p>
                  </div>
                  <div className="px-6 py-5">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-[#787774]">
                      Latest Data Pack
                    </p>
                    <p className="mt-1 text-[16px] font-semibold text-[#111111] tabular-nums">
                      {activeUkPeer.latest_period_end}
                    </p>
                    <p className="text-[11px] text-[#787774] tabular-nums">
                      Released {activeUkPeer.latest_filing_date}
                    </p>
                  </div>
                </div>
              )}

              {peers?.comparison_warning && (
                <div className="flex items-start gap-2 border-t border-[#EAEAEA] bg-[#FBF3DB]/70 px-6 py-3 text-[11px] leading-relaxed text-[#956400]">
                  <AlertTriangle
                    className="mt-0.5 h-3.5 w-3.5 shrink-0"
                    strokeWidth={2}
                  />
                  <span>
                    {peers.comparison_warning} Live-formula Excel forecast
                    workbooks and backtest bridges currently cover the 6 US
                    GAAP banks; switch the top slicer to{' '}
                    <strong>US Banks</strong> to inspect those workbooks.
                  </span>
                </div>
              )}
            </section>

            {/* UK-only Peer Comparison Matrix */}
            <PeerComparison
              data={peers}
              region="UK"
              selectedEntity={selectedEntity}
              onSelectEntity={setSelectedEntity}
              onSelectUkEntity={setSelectedUkEntity}
              selectedUkEntity={selectedUkEntity}
            />
          </>
        ) : (
          <>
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
                region="US"
                selectedEntity={selectedEntity}
                onSelectEntity={setSelectedEntity}
                onSelectUkEntity={setSelectedUkEntity}
                selectedUkEntity={selectedUkEntity}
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
          </>
        )}
      </main>

      {/* Minimal Governance Footer */}
      <footer className="mt-10 border-t border-[#EAEAEA] bg-[#FFFFFF]">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-3 px-6 py-6 text-[12px] text-[#787774]">
          <p className="max-w-4xl leading-relaxed">
            <span className="font-semibold text-[#111111]">
              SR 26-2 Governance Note:
            </span>{' '}
            Open-source point-in-time banking FP&amp;A and variance tooling
            demonstrating EDGAR/IR Data Pack ingestion and LibreOffice-evaluated
            Excel modeling. Not an institutionally validated model and not
            investment advice.
          </p>
          <span className="text-[11px] font-medium tracking-[0.06em] text-[#9B9A97]">
            {isUk ? 'HSBC · STAN' : 'JPM · BAC · C · WFC · GS · MS'}
          </span>
        </div>
      </footer>
    </div>
  );
}
