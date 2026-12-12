import { AppHeader, Meta, PageContainer, SectionTitle } from "@property/ui";

import { CorrectiveActionsPattern } from "@/features/correctiveActions/CorrectiveActionsPattern";

import styles from "../../page.module.css";

const NAV = [{ key: "search", href: "/", label: "Search" }] as const;

export default function CorrectiveActionsPatternPage(): React.ReactElement {
  return (
    <>
      <AppHeader container="profile" links={NAV} active="search" />
      <PageContainer width="profile">
        <section aria-labelledby="pattern-title" className={styles["section"]}>
          <SectionTitle as="h1" id="pattern-title">Corrective actions: every state</SectionTitle>
          <Meta>Made-up answers, for reference and screenshots. These are not a property.</Meta>
          <CorrectiveActionsPattern />
        </section>
      </PageContainer>
    </>
  );
}
