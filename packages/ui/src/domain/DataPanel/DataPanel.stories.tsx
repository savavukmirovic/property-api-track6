import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { PanelGrid } from "../../layout/PanelGrid/PanelGrid";
import { KeyValueList } from "../KeyValueList/KeyValueList";
import type { KeyValueItem } from "../KeyValueList/KeyValueList";
import { DataPanel } from "./DataPanel";
import type { DataPanelProps, PanelState } from "./types";

type Rows = readonly KeyValueItem[];

const ROWS: Rows = [
  { term: "Owner", value: "[OWNER NAME]" },
  { term: "Deed recorded", value: "[DATE]" },
  { term: "Document", value: "[DOC ID]" },
];

const states = {
  loading: { status: "loading" },
  loaded: { status: "loaded", data: ROWS, asOf: "2026-08-12" },
  lagging: {
    status: "stale",
    data: ROWS,
    asOf: "2025-02-01",
    verdict: "lagging",
    lagLabel: "lagging 3 mo",
  },
  stale: {
    status: "stale",
    data: ROWS,
    asOf: "2025-02-01",
    verdict: "stale",
    lagLabel: "lagging 21 mo",
  },
  empty: {
    status: "empty",
    asOf: "2026-08-12",
    message: "No violations on record for this BBL. Checked against ECB · HPD as of 12 Aug 2026.",
  },
  failed: {
    status: "failed",
    message:
      "We could not load violations. This is not the same as “no violations” — don’t rely on this section until it loads.",
    onRetry: fn(),
  },
} satisfies Record<string, PanelState<Rows>>;

const meta = {
  title: "Domain/DataPanel",
  component: DataPanel<Rows>,
  args: {
    title: "Violations",
    source: "ECB · HPD",
    state: states.loaded,
    renderData: (rows: Rows) => <KeyValueList items={rows} />,
  },
  decorators: [
    (Story, { parameters }) =>
      parameters["wide"] ? (
        <Story />
      ) : (
        <div style={{ maxWidth: "var(--layout-panel-min)" }}>
          <Story />
        </div>
      ),
  ],
} satisfies Meta<DataPanelProps<Rows>>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loading: Story = { args: { state: states.loading } };
export const Loaded: Story = {};
export const LoadedWithCaveat: Story = {
  args: {
    title: "Sale history",
    source: "ACRIS",
    caveat:
      "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat this history as incomplete.",
  },
};
export const StaleLagging: Story = { args: { state: states.lagging } };
export const StaleEscalated: Story = { args: { state: states.stale } };
export const Empty: Story = { args: { state: states.empty } };
export const Failed: Story = { args: { state: states.failed } };

export const MobileLoaded: Story = { args: { density: "mobile" } };
export const MobileStale: Story = { args: { density: "mobile", state: states.stale } };
export const MobileEmpty: Story = { args: { density: "mobile", state: states.empty } };
export const MobileFailed: Story = { args: { density: "mobile", state: states.failed } };
export const MobileLoading: Story = { args: { density: "mobile", state: states.loading } };

/** Loading, loaded, lagging, stale, empty and failed side by side. */
export const AllStates: Story = {
  parameters: { wide: true },
  render: (args) => (
    <PanelGrid>
      {Object.entries(states).map(([name, state]) => (
        <DataPanel key={name} {...args} title={`Violations · ${name}`} state={state} />
      ))}
    </PanelGrid>
  ),
};
