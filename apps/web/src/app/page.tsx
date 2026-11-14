import { Card, Meta, PageContainer, PageTitle } from "@property/ui";

import { SearchExperience } from "@/features/search/SearchExperience";
import { SearchPageHeader } from "@/features/search/SearchPageHeader";

import styles from "./page.module.css";

type HomePageProps = {
  searchParams: Promise<{ q?: string | string[] }>;
};

export default async function HomePage({
  searchParams,
}: HomePageProps): Promise<React.ReactElement> {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q : "";

  return (
    <>
      <SearchPageHeader />
      <PageContainer width="search">
        <section aria-labelledby="find-title" className={styles["section"]}>
          <PageTitle id="find-title">NYC Due Diligence</PageTitle>
          <Meta>
            Match confidence is visible before you click. Due diligence on the wrong building is the
            expensive mistake.
          </Meta>
          <Card elevated>
            <SearchExperience initialQuery={query} />
          </Card>
        </section>
      </PageContainer>
    </>
  );
}