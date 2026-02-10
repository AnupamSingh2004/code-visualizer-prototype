// BooleanStack Sample: Bubble Sort (Java)
// A simple sorting algorithm to demonstrate the visualization engine.
//
// Key invariants:
//   1. After pass i, the last i+1 elements are sorted and in final position.
//   2. arr[j] and arr[j+1] are the pair being compared.
//   3. After the algorithm completes, the entire array is sorted.

public class BubbleSort {
    public static void bubbleSort(int[] arr) {
        int n = arr.length;
        for (int i = 0; i < n - 1; i++) {
            for (int j = 0; j < n - i - 1; j++) {
                if (arr[j] > arr[j + 1]) {
                    int temp = arr[j];
                    arr[j] = arr[j + 1];
                    arr[j + 1] = temp;
                }
            }
        }
    }

    public static void main(String[] args) {
        int[] arr = {64, 34, 25, 12, 22};
        bubbleSort(arr);
        for (int val : arr) {
            System.out.print(val + " ");
        }
        System.out.println();
    }
}
