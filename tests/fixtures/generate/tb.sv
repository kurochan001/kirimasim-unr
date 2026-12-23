module tb;
  logic clk = 0, rst_n = 0, step = 0, hold = 0;
  dut dut (.*);
  always #5 clk = !clk;
  initial begin
    @(negedge clk) rst_n = 1;
    if ($test$plusargs("drive")) step = 1;
    repeat (6) @(negedge clk);
    $finish;
  end
endmodule
