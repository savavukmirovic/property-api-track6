import { AppHeader, Meta, PageContainer, SectionTitle } from "@property/ui";

import { PanelPattern } from "@/features/property/PanelPattern";

import styles from "../../page.module.css";

const NAV = [{ key: "search", href: "/", label: "Search" }] as const;

export default function PanelPatternPage(): React.ReactElement {
  return (
    <>
      <AppHeader container="search" links={NAV} active="search" />
      <PageContainer width="search">
        <section aria-labelledby="pattern-title" className={styles["section"]}>
          <SectionTitle id="pattern-title">Panel pattern</SectionTitle>
          <Meta>Reference for the four panel states. These are not a property.</Meta>
          <PanelPattern />
        </section>
      </PageContainer>
    </>
  );
}