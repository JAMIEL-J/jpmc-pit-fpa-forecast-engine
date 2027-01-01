import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Download,
  FileCheck2,
  GitCompareArrows,
  RefreshCw,
  Table2,
  Users,
  X,
} from 'lucide-react';
import { BacktestSection } from './components/BacktestSection';
import { ChecksSummary } from './components/ChecksSummary';
import { CompareBanksPage } from './components/CompareBanksPage';
import { ExcelPreview } from './components/ExcelPreview';
import { PeerComparison } from './components/PeerComparison';
import type {
  BacktestLeaderboard,
  BankCompareData,
  EntityId,
  PeersSummary,
  SignificantItemsData,
  VarianceBridges,
  WorkbookPreview,
} from './types';

export type Region = 'US' | 'UK';
type UkEntityId = 'HSBC' | 'STAN' | 'BCS' | 'NWG' | 'LYG';
type AppTab = 'workbook' | 'peers' | 'compare' | 'backtest' | 'audit';

const NAV_TABS: Array<{
  id: AppTab;
  label: string;
  Icon: typeof Table2;
}> = [
  { id: 'workbook', label: 'Live Workbook', Icon: Table2 },
  { id: 'peers', label: 'Peer Matrix', Icon: Users },
  { id: 'compare', label: 'Compare Banks', Icon: GitCompareArrows },
  { id: 'backtest', label: 'Backtest & Bridge', Icon: Activity },
  { id: 'audit', label: 'Audit Log', Icon: FileCheck2 },
];

function readInitialTab(): AppTab {
  const hash = window.location.hash.replace(/^#/, '');
  if (
    hash === 'workbook' ||
    hash === 'peers' ||
    hash === 'compare' ||
    hash === 'backtest' ||
    hash === 'audit'
  ) {
    return hash;
  }
  return 'workbook';
}

const US_ENTITIES: EntityId[] = ['JPM', 'BAC', 'C', 'WFC', 'GS', 'MS'];
const UK_ENTITIES: UkEntityId[] = ['HSBC', 'STAN', 'BCS', 'NWG', 'LYG'];
const UK_WORKBOOK_SET = new Set<UkEntityId>(['HSBC', 'STAN', 'BCS', 'NWG', 'LYG']);
const RAW_REPO_BASE =
  'https://raw.githubusercontent.com/JAMIEL-J/jpmc-pit-fpa-forecast-engine/main';
const SEEN_PERIODS_KEY = 'vintageline_seen_periods';
const REFRESH_RUNS_URL =
  'https://api.github.com/repos/JAMIEL-J/jpmc-pit-fpa-forecast-engine/actions/workflows/refresh-data.yml/runs?per_page=1';

type RunState = 'idle' | 'running' | 'failed';

interface WorkflowRunStatus {
  state: RunState;
  label: string;
  lastRunAt: string | null;
  url: string | null;
}

function parsePeriodsFromSummary(raw: unknown): {
  map: Record<string, string>;
  maxPeriod: string;
} {
  const map: Record<string, string> = {};
  if (!raw || typeof raw !== 'object') return { map, maxPeriod: '—' };
  const container = raw as { peers?: unknown; records?: unknown };
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(container.peers)
      ? container.peers
      : Array.isArray(container.records)
        ? container.records
        : [];
  for (const item of list) {
    if (!item || typeof item !== 'object') continue;
    const row = item as {
      entity_id?: unknown;
      latest_period_end?: unknown;
      latest_period?: unknown;
    };
    const eid = typeof row.entity_id === 'string' ? row.entity_id : null;
    const p =
      typeof row.latest_period_end === 'string' && row.latest_period_end
        ? row.latest_period_end
        : typeof row.latest_period === 'string' && row.latest_period
          ? row.latest_period
          : null;
    if (eid && p) map[eid] = p;
  }
  const vals = Object.values(map);
  const maxPeriod =
    vals.length === 0 ? '—' : vals.reduce((a, b) => (a >= b ? a : b));
  return { map, maxPeriod };
}

function readSeenPeriods(): Record<string, string> | null {
  try {
    const raw = window.localStorage.getItem(SEEN_PERIODS_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, string>;
    }
    return null;
  } catch {
    return null;
  }
}

function writeSeenPeriods(map: Record<string, string>): void {
  try {
    window.localStorage.setItem(SEEN_PERIODS_KEY, JSON.stringify(map));
  } catch {
    // Ignore storage quota / privacy mode failures.
  }
}

function formatRunTime(iso: string | null): string {
  if (!iso) return 'not yet run';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toISOString().replace('T', ' ').slice(0, 16) + 'Z';
}

export default function App() {
  const [region, setRegion] = useState<Region>('US');
  const [activeTab, setActiveTab] = useState<AppTab>(readInitialTab);
  const [selectedEntity, setSelectedEntity] = useState<EntityId>('JPM');
  const [selectedUkEntity, setSelectedUkEntity] = useState<UkEntityId>('HSBC');

  useEffect(() => {
    window.history.replaceState(null, '', `#${activeTab}`);
  }, [activeTab]);

  const [peers, setPeers] = useState<PeersSummary | null>(null);
  const [leaderboard, setLeaderboard] = useState<BacktestLeaderboard | null>(
    null
  );
  const [bridges, setBridges] = useState<VarianceBridges | null>(null);
  const [sigItems, setSigItems] = useState<SignificantItemsData | null>(null);
  const [compareData, setCompareData] = useState<BankCompareData | null>(null);

  const [preview, setPreview] = useState<WorkbookPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState<boolean>(true);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [newQuarters, setNewQuarters] = useState<string[]>([]);
  const [runStatus, setRunStatus] = useState<WorkflowRunStatus>({
    state: 'idle',
    label: 'checking…',
    lastRunAt: null,
    url: null,
  });
  const [checkingUpdates, setCheckingUpdates] = useState<boolean>(false);
  const [upToDateToast, setUpToDateToast] = useState<string | null>(null);

  const { map: currentPeriodsMap, maxPeriod: maxLatestPeriod } = useMemo(
    () => parsePeriodsFromSummary(peers),
    [peers]
  );

  const evaluateSeenPeriods = useCallback((summary: PeersSummary): string[] => {
    const { map: nextMap } = parsePeriodsFromSummary(summary);
    const stored = readSeenPeriods();
    if (!stored) {
      // First visit: silently seed localStorage so no false banner appears.
      writeSeenPeriods(nextMap);
      setNewQuarters([]);
      return [];
    }
    const bumped: string[] = [];
    for (const [eid, latest] of Object.entries(nextMap)) {
      const prev = stored[eid];
      if (prev && latest > prev) {
        bumped.push(`${eid} ${latest}`);
      }
    }
    setNewQuarters(bumped);
    return bumped;
  }, []);

  const pollWorkflowRun = useCallback(async (): Promise<WorkflowRunStatus> => {
    try {
      const res = await fetch(REFRESH_RUNS_URL, {
        headers: { Accept: 'application/vnd.github+json' },
      });
      if (!res.ok) {
        const label =
          res.status === 404
            ? 'workflow not found on main'
            : res.status === 403
              ? 'GitHub API rate-limited'
              : `GitHub API error (${res.status})`;
        const errStatus: WorkflowRunStatus = {
          state: res.status === 403 ? 'idle' : 'failed',
          label,
          lastRunAt: null,
          url: null,
        };
        setRunStatus(errStatus);
        return errStatus;
      }
      const data = (await res.json()) as {
        total_count?: number;
        workflow_runs?: Array<{
          status?: string;
          conclusion?: string | null;
          updated_at?: string;
          created_at?: string;
          html_url?: string;
        }>;
      };
      const latest = data.workflow_runs?.[0];
      if (data.total_count === 0 || !latest) {
        const empty: WorkflowRunStatus = {
          state: 'idle',
          label: 'not yet run',
          lastRunAt: null,
          url: null,
        };
        setRunStatus(empty);
        return empty;
      }
      const isRunning =
        latest.status === 'in_progress' ||
        latest.status === 'queued' ||
        latest.status === 'waiting';
      const isFailed =
        !isRunning &&
        latest.conclusion != null &&
        latest.conclusion !== 'success' &&
        latest.conclusion !== 'skipped';
      const ts = latest.updated_at ?? latest.created_at ?? null;
      const outcome = isRunning
        ? (latest.status ?? 'in_progress')
        : (latest.conclusion ?? latest.status ?? 'completed');
      const next: WorkflowRunStatus = {
        state: isRunning ? 'running' : isFailed ? 'failed' : 'idle',
        label: `${outcome} · ${formatRunTime(ts)}`,
        lastRunAt: ts,
        url: latest.html_url ?? null,
      };
      setRunStatus(next);
      return next;
    } catch {
      const fallback: WorkflowRunStatus = {
        state: 'idle',
        label: 'GitHub API unreachable',
        lastRunAt: null,
        url: null,
      };
      setRunStatus(fallback);
      return fallback;
    }
  }, []);

  const handleCheckUpdates = useCallback(async () => {
    setCheckingUpdates(true);
    setUpToDateToast(null);
    try {
      const [pRes, wf] = await Promise.all([
        fetch('/data/peers_summary.json', { cache: 'no-store' }),
        pollWorkflowRun(),
      ]);
      if (pRes.ok) {
        const fresh = (await pRes.json()) as PeersSummary;
        setPeers(fresh);
        const bumped = evaluateSeenPeriods(fresh);
        if (bumped.length > 0) {
          // Reload all companion summary JSONs and active workbook preview so UI stays in sync (L1).
          const targetId = region === 'UK' ? selectedUkEntity : selectedEntity;
          const [lRes, bRes, sRes, prRes] = await Promise.all([
            fetch('/data/backtest_leaderboard.json', { cache: 'no-store' }),
            fetch('/data/variance_bridges.json', { cache: 'no-store' }),
            fetch('/data/significant_items.json', { cache: 'no-store' }),
            fetch(`/data/preview/${targetId}.json`, { cache: 'no-store' }),
          ]);
          if (lRes.ok) setLeaderboard((await lRes.json()) as BacktestLeaderboard);
          if (bRes.ok) setBridges((await bRes.json()) as VarianceBridges);
          if (sRes.ok) setSigItems((await sRes.json()) as SignificantItemsData);
          if (prRes.ok) setPreview((await prRes.json()) as WorkbookPreview);
        } else {
          const { maxPeriod } = parsePeriodsFromSummary(fresh);
          const displayMax = maxPeriod !== '—' ? maxPeriod : maxLatestPeriod;
          setUpToDateToast(
            `Up to date — no new quarters released. All banks are on the latest available quarter (${displayMax}). Workflow status: ${wf.label}.`
          );
        }
      } else {
        setUpToDateToast(
          `Could not refresh peer summary data (HTTP ${pRes.status}). Latest loaded quarter: ${maxLatestPeriod}. Workflow status: ${wf.label}.`
        );
      }
    } finally {
      setCheckingUpdates(false);
    }
  }, [
    evaluateSeenPeriods,
    maxLatestPeriod,
    pollWorkflowRun,
    region,
    selectedEntity,
    selectedUkEntity,
  ]);

  const handleDismissNewQuarters = useCallback(() => {
    if (Object.keys(currentPeriodsMap).length > 0) {
      writeSeenPeriods(currentPeriodsMap);
    }
    setNewQuarters([]);
  }, [currentPeriodsMap]);

  useEffect(() => {
    let active = true;
    async function loadSummaryData() {
      const [pRes, lRes, bRes, sRes, cRes] = await Promise.all([
        fetch('/data/peers_summary.json'),
        fetch('/data/backtest_leaderboard.json'),
        fetch('/data/variance_bridges.json'),
        fetch('/data/significant_items.json'),
        fetch('/data/bank_compare.json'),
      ]);
      if (!active) return;
      if (pRes.ok) {
        const summary = (await pRes.json()) as PeersSummary;
        setPeers(summary);
        evaluateSeenPeriods(summary);
      }
      if (lRes.ok) setLeaderboard((await lRes.json()) as BacktestLeaderboard);
      if (bRes.ok) setBridges((await bRes.json()) as VarianceBridges);
      if (sRes.ok) setSigItems((await sRes.json()) as SignificantItemsData);
      if (cRes.ok) setCompareData((await cRes.json()) as BankCompareData);
    }
    loadSummaryData().catch((err) => {
      console.error('Failed to load dashboard JSON:', err);
    });
    pollWorkflowRun();
    return () => {
      active = false;
    };
  }, [evaluateSeenPeriods, pollWorkflowRun]);

  useEffect(() => {
    const targetId = region === 'UK' ? selectedUkEntity : selectedEntity;
    if (region === 'UK' && !UK_WORKBOOK_SET.has(selectedUkEntity)) {
      setPreview(null);
      setPreviewLoading(false);
      setPreviewError(null);
      return;
    }
    let active = true;
    setPreviewLoading(true);
    setPreviewError(null);
    fetch(`/data/preview/${targetId}.json`)
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(
            `Could not load /data/preview/${targetId}.json (${res.status})`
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
  }, [selectedEntity, selectedUkEntity, region]);

  const isUk = region === 'UK';
  const showHeaderSelectors =
    activeTab === 'workbook' || activeTab === 'audit';
  const activeAnyEntity = (isUk ? selectedUkEntity : selectedEntity) as EntityId;
  const downloadUrl = `${RAW_REPO_BASE}/output/${activeAnyEntity}_FY25_FY26_FPA_Model.xlsx`;

  return (
    <div className="min-h-[100dvh] bg-[#F7F6F3] text-[#2F3437]">
      {/* Refined Editorial Header — FP&A Analyst Workspace */}
      <header className="sticky top-0 z-40 border-b border-[#EAEAEA] bg-[#FFFFFF]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-6 py-3">
          {/* Brand + Accounting Basis */}
          <div className="flex min-w-0 items-center gap-2.5">
            <h1 className="text-[18px] font-semibold tracking-[-0.025em] text-[#111111]">
              Vintageline
            </h1>
            {isUk ? (
              <span className="rounded-full border border-[#1F6C9F]/20 bg-[#E1F3FE] px-2.5 py-0.5 text-[11px] font-medium tracking-[0.01em] text-[#1F6C9F] whitespace-nowrap">
                IFRS 9 · USD
              </span>
            ) : (
              <span className="rounded-full border border-[#EAEAEA] bg-[#F7F6F3] px-2.5 py-0.5 text-[11px] font-medium tracking-[0.01em] text-[#787774] whitespace-nowrap">
                US GAAP · CECL (ASC 326)
              </span>
            )}
          </div>

          {/* Right Controls: Selectors (Live Workbook & Audit Log) + Update Status Pill */}
          <div className="flex flex-wrap items-center gap-2">
            {showHeaderSelectors && (
              <>
                <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                  <button
                    type="button"
                    onClick={() => setRegion('US')}
                    className={`rounded-[5px] px-2.5 py-1 text-[12px] font-medium transition-colors whitespace-nowrap active:scale-[0.98] ${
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
                    className={`rounded-[5px] px-2.5 py-1 text-[12px] font-medium transition-colors whitespace-nowrap active:scale-[0.98] ${
                      region === 'UK'
                        ? 'border border-[#EAEAEA] bg-[#FFFFFF] text-[#111111]'
                        : 'border border-transparent text-[#787774] hover:text-[#111111]'
                    }`}
                  >
                    UK Banks
                  </button>
                </div>

                {isUk ? (
                  <div className="flex rounded-md border border-[#EAEAEA] bg-[#F7F6F3] p-0.5">
                    {UK_ENTITIES.map((eid) => (
                      <button
                        key={eid}
                        type="button"
                        onClick={() => setSelectedUkEntity(eid)}
                        className={`rounded-[5px] px-2.5 py-1 text-[12px] font-medium transition-colors active:scale-[0.98] ${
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
                        className={`rounded-[5px] px-2.5 py-1 text-[12px] font-medium transition-colors active:scale-[0.98] ${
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

                {(!isUk || UK_WORKBOOK_SET.has(selectedUkEntity)) && (
                  <a
                    href={downloadUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-md bg-[#111111] px-3 py-1.5 text-[12px] font-medium text-[#FFFFFF] whitespace-nowrap transition-all hover:bg-[#333333] active:scale-[0.98]"
                  >
                    <Download className="h-3.5 w-3.5" strokeWidth={1.75} />
                    Download .xlsx
                  </a>
                )}
              </>
            )}

            <button
              type="button"
              onClick={handleCheckUpdates}
              disabled={checkingUpdates}
              title={`Latest quarter: ${maxLatestPeriod} · Workflow status: ${runStatus.label} · Weekly refresh checks US GAAP SEC filings and macro vintages; model cutoffs advance on explicit quarterly releases.`}
              className="inline-flex h-[32px] items-center gap-2 rounded-md border border-[#EAEAEA] bg-[#FFFFFF] px-3 text-[12px] font-medium text-[#2F3437] whitespace-nowrap transition-all hover:border-[#D4D3CE] hover:bg-[#F7F6F3] active:scale-[0.98] disabled:opacity-60"
            >
              <span
                className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                  runStatus.state === 'running'
                    ? 'animate-pulse bg-[#9A6700]'
                    : runStatus.state === 'failed'
                      ? 'bg-[#C44545]'
                      : 'bg-[#3B7A57]'
                }`}
              />
              <span>
                {runStatus.state === 'running'
                  ? 'Refreshing…'
                  : runStatus.state === 'failed'
                    ? 'Refresh failed'
                    : 'Check updates'}
              </span>
              <RefreshCw
                className={`h-3 w-3 shrink-0 text-[#787774] ${
                  checkingUpdates ? 'animate-spin' : ''
                }`}
                strokeWidth={1.75}
              />
            </button>
          </div>
        </div>
      </header>

      {/* Release Notification Banners */}
      {(newQuarters.length > 0 || upToDateToast) && (
        <div className="mx-auto max-w-[1400px] px-6 pt-4">
          {newQuarters.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#3B7A57]/25 bg-[#EDF3EC] px-4 py-2.5 text-[13px] text-[#2F5D44]">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[#3B7A57]" />
                <span>
                  <span className="font-semibold">New quarter ingested:</span>{' '}
                  {newQuarters.join(', ')}
                </span>
              </div>
              <button
                type="button"
                onClick={handleDismissNewQuarters}
                className="inline-flex items-center gap-1 rounded-md border border-[#3B7A57]/25 bg-[#FFFFFF] px-2.5 py-1 text-[11px] font-medium text-[#2F5D44] transition-colors hover:bg-[#F7F6F3]"
              >
                <X className="h-3 w-3" />
                Dismiss
              </button>
            </div>
          )}

          {upToDateToast && newQuarters.length === 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#EAEAEA] bg-[#FFFFFF] px-4 py-2.5 text-[12.5px] text-[#2F3437]">
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-[#3B7A57]" />
                <span className="tabular-nums">{upToDateToast}</span>
              </div>
              <button
                type="button"
                onClick={() => setUpToDateToast(null)}
                aria-label="Close notification"
                className="rounded p-1 text-[#787774] transition-colors hover:bg-[#F7F6F3] hover:text-[#111111]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      )}

      {/* Pinned 4-Tab Navigation Bar */}
      <nav
        aria-label="Primary sections"
        className="border-b border-[#EAEAEA] bg-[#FFFFFF]"
      >
        <div className="mx-auto flex max-w-[1400px] items-center gap-1 overflow-x-auto px-6">
          {NAV_TABS.map(({ id, label, Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[12.5px] font-medium whitespace-nowrap transition-colors active:scale-[0.99] ${
                  active
                    ? 'border-[#111111] text-[#111111]'
                    : 'border-transparent text-[#787774] hover:border-[#D4D3CE] hover:text-[#111111]'
                }`}
              >
                <Icon className="h-3.5 w-3.5" strokeWidth={1.75} />
                {label}
              </button>
            );
          })}
        </div>
      </nav>

      {/* Main Content — Active Tab */}
      <main className="mx-auto max-w-[1400px] space-y-6 px-6 py-7">
        {activeTab === 'workbook' && (
          <div className="animate-reveal">
            {isUk && !UK_WORKBOOK_SET.has(selectedUkEntity) ? (
              <div className="rounded-xl border border-[#EAEAEA] bg-[#FFFFFF] px-6 py-12 text-center">
                <p className="text-[14px] font-semibold text-[#111111]">
                  {selectedUkEntity} — Actuals &amp; Ratios Active (No Excel Forecast Workbook Yet)
                </p>
                <p className="mx-auto mt-1.5 max-w-lg text-[12.5px] leading-relaxed text-[#787774]">
                  {selectedUkEntity} quarterly Income Statement and Balance Sheet actuals (GBP translated to USD via FRED DEXUSUK) are live in DuckDB and ready for analysis in{' '}
                  <button
                    type="button"
                    onClick={() => setActiveTab('peers')}
                    className="font-medium text-[#1F6C9F] hover:underline"
                  >
                    Peer Matrix
                  </button>{' '}
                  and{' '}
                  <button
                    type="button"
                    onClick={() => setActiveTab('compare')}
                    className="font-medium text-[#1F6C9F] hover:underline"
                  >
                    Compare Banks
                  </button>
                  . 6-tab Excel forecast workbooks are currently built for JPM–MS, HSBC, and STAN.
                </p>
              </div>
            ) : (
              <ExcelPreview
                preview={preview}
                loading={previewLoading}
                error={previewError}
              />
            )}
          </div>
        )}

        {activeTab === 'peers' && (
          <div className="animate-reveal space-y-6">
            <PeerComparison
              data={peers}
              region="US"
              selectedEntity={activeAnyEntity}
            />
            <PeerComparison
              data={peers}
              region="UK"
              selectedEntity={activeAnyEntity}
            />
          </div>
        )}

        {activeTab === 'compare' && (
          <div className="animate-reveal">
            <CompareBanksPage data={compareData} />
          </div>
        )}

        {activeTab === 'backtest' && (
          <div className="animate-reveal">
            <BacktestSection
              leaderboard={leaderboard}
              bridges={bridges}
              sigItems={sigItems}
              region={region}
              selectedEntity={activeAnyEntity}
              onSelectAnyEntity={(eid) => {
                if (
                  eid === 'HSBC' ||
                  eid === 'STAN' ||
                  eid === 'BCS' ||
                  eid === 'NWG' ||
                  eid === 'LYG'
                ) {
                  setRegion('UK');
                  setSelectedUkEntity(eid);
                } else {
                  setRegion('US');
                  setSelectedEntity(eid as EntityId);
                }
              }}
              section="backtest"
            />
          </div>
        )}

        {activeTab === 'audit' && (
          <div className="animate-reveal space-y-6">
            <ChecksSummary preview={preview} />
            <BacktestSection
              leaderboard={leaderboard}
              bridges={bridges}
              sigItems={sigItems}
              region={region}
              selectedEntity={activeAnyEntity}
              section="audit"
            />
          </div>
        )}
      </main>

      {/* Minimal Governance Footer */}
      <footer className="mt-10 border-t border-[#EAEAEA] bg-[#FFFFFF]">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-6 py-5 text-[12px] text-[#787774]">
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
            {isUk
              ? 'HSBC · STAN · BCS · NWG · LYG'
              : 'JPM · BAC · C · WFC · GS · MS'}
          </span>
        </div>
      </footer>
    </div>
  );
}
