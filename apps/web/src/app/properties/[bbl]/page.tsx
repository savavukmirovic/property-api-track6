import { Suspense } from "react";

import { PropertyProfileView } from "@/features/property/PropertyProfileView";

type PageProps = {
  params: Promise<{ bbl: string }>;
};

export default async function PropertyPage({ params }: PageProps): Promise<React.ReactElement> {
  const { bbl } = await params;
  return (
    <Suspense>
      <PropertyProfileView bbl={bbl} />
    </Suspense>
  );
}