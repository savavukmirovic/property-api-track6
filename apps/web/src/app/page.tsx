import { AppHeader, Card, Meta, PageContainer, PageTitle, SectionTitle } from "@property/ui";

import { PanelPattern } from "@/features/property/PanelPattern";
import { SearchBox } from "@/features/search/SearchBox";

import styles from "./page.module.css";

const NAV = [{ key: "search", href: "/", label: "Search" }] as const;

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
      <AppHeader container="search" links={NAV} active="search" />
      <PageContainer width="search">
        <section aria-labelledby="find-title" className={styles["section"]}>
          <PageTitle id="find-title">Find a property</PageTitle>
          <Meta>
            Match confidence is visible before you click. Due diligence on the wrong building is
            the expensive mistake.
          </Meta>
          <Card elevated>
            <SearchBox query={query} />
          </Card>
        </section>
        <section aria-labelledby="pattern-title" className={styles["section"]}>
          <SectionTitle id="pattern-title">Panel pattern</SectionTitle>
          <Meta>Reference for the panel states. These are not a property.</Meta>
          <PanelPattern />
        </section>
      </PageContainer>
    </>
  );
}
