import type { ReactNode } from "react";
import styles from "./Card.module.css";

export interface CardProps {
  title?: string;
  children: ReactNode;
}

/** 白底圆角卡片，用来给一组内容分区。 */
export function Card({ title, children }: CardProps) {
  return (
    <section className={styles.card}>
      {title && <h2 className={styles.title}>{title}</h2>}
      {children}
    </section>
  );
}
