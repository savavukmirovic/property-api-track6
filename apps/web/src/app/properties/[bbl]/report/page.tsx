import { PropertyReportView } from "@/features/property/PropertyReportView";

type PageProps = {
  params: Promise<{ bbl: string }>;
};

export default async function PropertyReportPage({ params }: PageProps): Promise<React.ReactElement> {
  const { bbl } = await params;
  return <PropertyReportView bbl={bbl} />;
}