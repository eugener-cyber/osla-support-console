import { toggleTheme, uiSlice } from './uiSlice';

describe('тема интерфейса', () => {
  it('переключается туда и обратно', () => {
    const dark = uiSlice.reducer(undefined, toggleTheme());
    expect(dark.theme).toBe('dark');
    expect(uiSlice.reducer(dark, toggleTheme()).theme).toBe('light');
  });
});
