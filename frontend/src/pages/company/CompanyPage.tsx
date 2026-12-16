import { useParams } from 'react-router';

export function CompanyPage() {
  const { companyId } = useParams();
  return (
    <>
      <h1>Карточка компании</h1>
      <p>{companyId}</p>
    </>
  );
}
