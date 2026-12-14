module tb;
  logic clk = 0, rst_n = 0, en = 0, ld = 0;
  xgap dut(.clk(clk), .rst_n(rst_n), .en(en), .ld(ld));
  always #5 clk = ~clk;
  initial begin
    #10 rst_n = 1;
    if ($test$plusargs("drive")) en = 1;
    #10 en = 0;
    #20 ld = 1;
    #10 ld = 0;
    #20 $finish;
  end
endmodule
