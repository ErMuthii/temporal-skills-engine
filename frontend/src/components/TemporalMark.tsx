const markUrl = `${import.meta.env.BASE_URL}brand/temporal-skills.svg`;

export default function TemporalMark({ className }: { className?: string }) {
  return <img src={markUrl} width={36} height={36} className={className} alt="" />;
}
