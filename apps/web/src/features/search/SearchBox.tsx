import { Button, SearchField } from "@property/ui";

import styles from "./SearchBox.module.css";

export function SearchBox({ query }: { query: string }): React.ReactElement {
  return (
    <form role="search" method="get" className={styles["form"]}>
      <SearchField
        label="Search an address or BBL"
        id="address"
        name="q"
        defaultValue={query}
        placeholder="e.g. 350 5th Ave, Manhattan"
        className={styles["field"]}
      />
      <Button type="submit" variant="primary" size="lg">
        Search
      </Button>
    </form>
  );
}
