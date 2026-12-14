module tb;
  logic clk = 0, en = 0;
  xgap dut(.clk(clk), .en(en));
  always #5 clk = ~clk;
  initial begin
    if ($test$plusargs("drive")) en = 1;
    #10 en = 0;
    #40 $finish;
  end
endmodule
