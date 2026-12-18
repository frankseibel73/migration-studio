import type { ComponentType } from "react";
import type { ProjectDetail, StepKey } from "../api/types";
import CleanupStep from "../steps/CleanupStep";
import ExtractionStep from "../steps/ExtractionStep";
import LoadStep from "../steps/LoadStep";
import LookupsStep from "../steps/LookupsStep";
import ReportStep from "../steps/ReportStep";
import SourceStep from "../steps/SourceStep";

export interface StepProps {
  project: ProjectDetail;
}

export interface StepDef {
  key: StepKey;
  label: string;
  component: ComponentType<StepProps>;
}

/** The six workspace steps, in spec order. */
export const STEPS: StepDef[] = [
  { key: "source", label: "Source", component: SourceStep },
  { key: "extraction", label: "Extraction", component: ExtractionStep },
  { key: "lookups", label: "Lookups", component: LookupsStep },
  { key: "load", label: "Load", component: LoadStep },
  { key: "report", label: "Report", component: ReportStep },
  { key: "cleanup", label: "Cleanup", component: CleanupStep },
];

export const isStepKey = (s: string | undefined): s is StepKey => STEPS.some((d) => d.key === s);
