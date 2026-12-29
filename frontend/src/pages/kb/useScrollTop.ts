import { useEffect } from 'react';
import { NavigationType, useNavigationType } from 'react-router';

/**
 * Новая страница открывается сверху (#360): из длинного списка раздела статья иначе открылась бы
 * на середине. При «Назад» место на странице возвращает сам браузер.
 */
export function useScrollTop(page: string) {
  const type = useNavigationType();
  useEffect(() => {
    if (type !== NavigationType.Pop) {
      window.scrollTo(0, 0);
    }
    // Только при смене страницы: поиск меняет адрес, но прокрутку не сбивает.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page]);
}
